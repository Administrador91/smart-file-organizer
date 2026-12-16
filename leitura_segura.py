"""Analise somente leitura de uma pasta selecionada pelo usuario."""

import hashlib
import os
import stat
from collections import defaultdict
from pathlib import Path

from main import classificar_arquivo

IGNORAR_PASTAS = {
    "windows", "program files", "program files (x86)",
    "programdata", "appdata", "$recycle.bin",
    "system volume information", ".git", ".venv",
    "node_modules", "__pycache__"
}

# Metadados do Windows que nao devem contar como arquivos de usuario.
IGNORAR_ARQUIVOS = {"desktop.ini", "thumbs.db", "ehthumbs.db"}
ATRIBUTO_SISTEMA = getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)

# Atributos do Windows que sinalizam links, arquivos offline
# ou conteudos que podem precisar ser baixados.
ATRIBUTOS_IGNORADOS = (
    getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    | getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000)
    | getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_OPEN", 0x40000)
    | getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS", 0x400000)
)


class ItemIgnorado(Exception):
    """Arquivo ou pasta que nao deve ser percorrido."""


def consultar_item(caminho):
    info = caminho.lstat()

    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & ATRIBUTOS_IGNORADOS
    ):
        raise ItemIgnorado("Link, item offline ou ponto de reanalise.")

    return info


def validar_pasta(pasta):
    pasta = Path(os.path.abspath(pasta))

    if pasta == Path(pasta.anchor):
        raise ValueError("Selecione uma subpasta, nao uma unidade inteira.")

    if any(parte.casefold() in IGNORAR_PASTAS for parte in pasta.parts):
        raise ValueError("Pasta de sistema ou de desenvolvimento bloqueada.")

    # Verifica os componentes do caminho antes de iniciar.
    for diretorio in list(reversed(pasta.parents)) + [pasta]:
        try:
            info = consultar_item(diretorio)
        except ItemIgnorado:
            raise ValueError("Escolha uma pasta local sem links ou itens offline.")

        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Caminho de pasta invalido.")

    return pasta


def assinatura(info):
    return (
        info.st_size,
        info.st_mtime_ns,
        info.st_dev,
        info.st_ino
    )


def hash_seguro(arquivo, info_esperada):
    antes = consultar_item(arquivo)

    if (
        not stat.S_ISREG(antes.st_mode)
        or assinatura(antes) != assinatura(info_esperada)
    ):
        raise OSError("Arquivo alterado durante a analise.")

    sha256 = hashlib.sha256()

    with arquivo.open("rb") as conteudo:
        if assinatura(os.fstat(conteudo.fileno())) != assinatura(antes):
            raise OSError("Arquivo alterado antes da leitura.")

        while True:
            bloco = conteudo.read(1024 * 1024)

            if not bloco:
                break

            sha256.update(bloco)

    depois = consultar_item(arquivo)

    if assinatura(antes) != assinatura(depois):
        raise OSError("Arquivo alterado durante a leitura.")

    return sha256.hexdigest()


def analisar_somente_leitura(pasta):
    pasta = validar_pasta(pasta)

    resultados = []
    erros = []
    ignorados = 0
    por_tamanho = defaultdict(list)

    for base, diretorios, arquivos in os.walk(
        pasta,
        followlinks=False,
        onerror=lambda erro: erros.append(str(erro))
    ):
        base = Path(base)
        permitidos = []

        try:
            consultar_item(base)
        except (OSError, ItemIgnorado) as erro:
            diretorios[:] = []
            erros.append(f"{base}: {erro}")
            continue

        for nome in sorted(diretorios):

            if nome.casefold() in IGNORAR_PASTAS or nome.startswith("."):
                ignorados += 1
                continue

            try:
                info = consultar_item(base / nome)

                if not stat.S_ISDIR(info.st_mode):
                    ignorados += 1
                    continue

                permitidos.append(nome)

            except ItemIgnorado:
                ignorados += 1

            except OSError as erro:
                erros.append(str(erro))

        diretorios[:] = permitidos

        for nome in sorted(arquivos):
            if nome.casefold() in IGNORAR_ARQUIVOS:
                ignorados += 1
                continue

            arquivo = base / nome

            try:
                info = consultar_item(arquivo)

                if (
                    not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & ATRIBUTO_SISTEMA
                ):
                    ignorados += 1
                    continue

                item = {
                    "nome": str(arquivo.relative_to(pasta)),
                    "categoria": classificar_arquivo(arquivo.suffix),
                    "tamanho": info.st_size,
                    "status": "SEM DUPLICATA DETECTADA",
                    "hash": None
                }

                resultados.append(item)
                por_tamanho[info.st_size].append((arquivo, info, item))

            except ItemIgnorado:
                ignorados += 1

            except OSError as erro:
                erros.append(str(erro))

    # Arquivos de tamanhos diferentes nao podem ser copias identicas.
    # Calculamos o hash apenas dos grupos com tamanhos iguais.
    for grupo in por_tamanho.values():

        if len(grupo) < 2:
            continue

        hashes = set()

        for arquivo, info, item in grupo:

            try:
                hash_arquivo = hash_seguro(arquivo, info)
                item["hash"] = hash_arquivo

                if hash_arquivo in hashes:
                    item["status"] = "DUPLICADO"
                else:
                    hashes.add(hash_arquivo)

            except (OSError, ItemIgnorado) as erro:
                item["status"] = "ERRO DE LEITURA"
                erros.append(f"{item['nome']}: {erro}")

    resultados.sort(key=lambda item: item["nome"].casefold())

    return {
        "arquivos": resultados,
        "erros": erros,
        "ignorados": ignorados,
        "duplicados": sum(
            item["status"] == "DUPLICADO"
            for item in resultados
        )
    }


if __name__ == "__main__":

    pasta = Path(__file__).resolve().parent / "arquivos_teste"

    try:
        resultado = analisar_somente_leitura(pasta)

        for item in resultado["arquivos"]:
            print(f"{item['nome']} | {item['status']}")

        print(f"Arquivos: {len(resultado['arquivos'])}")
        print(f"Duplicados: {resultado['duplicados']}")
        print(f"Itens ignorados: {resultado['ignorados']}")
        print(f"Erros: {len(resultado['erros'])}")
        print("Nenhum arquivo foi movimentado ou excluido.")

    except (OSError, ValueError) as erro:
        print(f"Analise interrompida: {erro}")
