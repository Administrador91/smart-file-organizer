"""Smart File Organizer V3.1: organizacao real controlada de Downloads.

Somente arquivos soltos, em Windows, apos selecao e confirmacao. Nunca
exclui definitivamente, nunca sobrescreve, nao percorre subpastas.
O backup local verifica o conteudo principal, nao substitui backup externo.
"""

import hashlib
import os
import re
import shutil
import sqlite3
import stat
import threading
import time
import uuid
import unicodedata
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue

import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog

from leitura_segura import (
    ItemIgnorado, IGNORAR_ARQUIVOS, assinatura, consultar_item,
    hash_seguro, validar_pasta,
)

DOWNLOADS = Path.home() / "Downloads"
MAX_ARQUIVOS = 100
MAX_BYTES = 5_000_000_000
IDADE_MINIMA = 10 * 60
CONTROLE = ".sfo_controle"
BANCO = "historico.db"
REGEX_SESSAO = r"SFO_(?:Organizados|Quarentena)_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}"
CATEGORIAS = {
    "Documentos": {".pdf", ".docx", ".doc", ".odt", ".txt", ".rtf"},
    "Planilhas": {".xlsx", ".xls", ".xlsm", ".csv", ".ods"},
    "Apresentacoes": {".pptx", ".ppt", ".odp"},
    "Imagens": {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".heic"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Audios": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Compactados": {".zip", ".7z", ".rar"},
}
POR_EXTENSAO = {ext: categoria for categoria, extensoes in CATEGORIAS.items() for ext in extensoes}
# Codigo e instaladores avulsos exigem uma opcao explicita.
EXTRAS = {
    "Programacao": {".py", ".js", ".php", ".html", ".htm", ".css", ".sql", ".ipynb", ".ts", ".java", ".c", ".cpp", ".cs"},
    "Instaladores": {".exe", ".msi"},
}
POR_EXTENSAO_EXTRA = {ext: categoria for categoria, extensoes in EXTRAS.items() for ext in extensoes}
CATEGORIA_PERMITIDA = {**POR_EXTENSAO, **POR_EXTENSAO_EXTRA}
EXT_COPIAS = set(POR_EXTENSAO) | EXTRAS["Programacao"]
ATRIBUTOS_PROTEGIDOS = (
    getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)
    | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)
    | getattr(stat, "FILE_ATTRIBUTE_READONLY", 0x1)
)


@dataclass(frozen=True)
class ItemPlano:
    nome: str
    categoria: str
    tamanho: int
    assinatura: tuple
    referencia: str = ""
    assinatura_ref: tuple = ()
    sha256: str = ""


def nome_seguro(nome):
    return (
        isinstance(nome, str) and bool(nome)
        and nome not in {".", ".."} and not nome.startswith(".")
        and not nome.endswith((" ", "."))
        and not any(c in nome for c in '/\\:\x00')
        and nome.casefold() not in IGNORAR_ARQUIVOS
    )


def pasta_downloads():
    # Nao recebe caminhos arbitrarios do usuario nem aceita unidade inteira.
    pasta = Path(os.path.abspath(DOWNLOADS))
    return validar_pasta(pasta)


def info_arquivo(caminho, proteger=False):
    info = consultar_item(caminho)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError(f"Arquivo nao regular ou com links fisicos: {caminho.name}")
    if proteger and getattr(info, "st_file_attributes", 0) & ATRIBUTOS_PROTEGIDOS:
        raise OSError(f"Arquivo protegido: {caminho.name}")
    return info


def verificar_hash(caminho, esperado, assinatura_esperada=None, proteger=False):
    pasta_downloads()
    validar_pasta(caminho.parent)
    info = info_arquivo(caminho, proteger)
    if assinatura_esperada is not None and assinatura(info) != assinatura_esperada:
        raise OSError(f"Arquivo mudou depois da previa: {caminho.name}")
    atual = hash_seguro(caminho, info)
    if atual != esperado:
        raise OSError(f"SHA-256 diferente: {caminho.name}")
    return info


def verificar_ausencia(caminho):
    try:
        caminho.lstat()
    except FileNotFoundError:
        return
    raise FileExistsError(f"Destino ja existe: {caminho.name}")


def previa(modo, incluir_extras=False):
    if modo not in {"organizar", "assunto", "quarentena"}:
        raise ValueError("Modo invalido.")
    raiz = pasta_downloads()
    candidatos = []
    ignorados = 0
    erros = []
    agora = time.time()
    categorias = CATEGORIA_PERMITIDA if incluir_extras else POR_EXTENSAO
    for caminho in sorted(raiz.iterdir(), key=lambda p: p.name.casefold()):
        if not nome_seguro(caminho.name):
            ignorados += 1
            continue
        extensao = caminho.suffix.casefold()
        if extensao not in (categorias if modo in {"organizar", "assunto"} else EXT_COPIAS):
            ignorados += 1
            continue
        try:
            # Documentos HTML com uma pasta de recursos associada nao sao avulsos.
            if extensao in {".html", ".htm"} and any(
                (raiz / (caminho.stem + sufixo)).exists()
                for sufixo in ("_files", "_arquivos", ".files")
            ):
                ignorados += 1
                continue
            info = info_arquivo(caminho, proteger=True)
            recente = max(info.st_mtime, getattr(info, "st_birthtime", info.st_mtime))
            if agora - recente < IDADE_MINIMA:
                ignorados += 1
                continue
            candidatos.append((caminho, info))
        except (OSError, ItemIgnorado):
            ignorados += 1

    if modo in {"organizar", "assunto"}:
        return [
            ItemPlano(
                p.name,
                destino_assunto(p.name, categorias[p.suffix.casefold()]) if modo == "assunto"
                else categorias[p.suffix.casefold()],
                i.st_size, assinatura(i)
            )
            for p, i in candidatos
        ], ignorados, erros

    # Apenas arquivos soltos e de mesmo tamanho entram na comparacao.
    tamanhos = {}
    for p, i in candidatos:
        tamanhos.setdefault(i.st_size, []).append((p, i))
    copias = []
    for grupo in tamanhos.values():
        if len(grupo) < 2:
            continue
        referencias = {}
        for p, i in grupo:
            try:
                digest = hash_seguro(p, i)
                if digest not in referencias:
                    referencias[digest] = (p, i)
                    continue
                ref, info_ref = referencias[digest]
                copias.append(ItemPlano(
                    p.name, "Possiveis_exclusoes", i.st_size, assinatura(i),
                    ref.name, assinatura(info_ref), digest,
                ))
            except (OSError, ItemIgnorado) as erro:
                erros.append(f"{p.name}: {erro}")
    copias.sort(key=lambda item: item.nome.casefold())
    return copias, ignorados, erros


def nome_sessao(modo):
    tipo = "Quarentena" if modo == "quarentena" else "Organizados"
    return f"SFO_{tipo}_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"


def normalizar_nome(nome):
    texto = unicodedata.normalize("NFKD", nome.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " " + re.sub(r"[^a-z0-9]+", " ", texto).strip() + " "


def assunto_seguro(nome):
    proibidos = {"con", "prn", "aux", "nul"} | {
        f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)
    }
    return isinstance(nome, str) and 1 <= len(nome) <= 60 and nome == nome.strip() and (
        nome.casefold() not in proibidos and nome[0].isalnum()
        and all(c.isalnum() or c in " _-" for c in nome)
    )


def sugerir_assunto(nome):
    """Heuristicas pelo nome, sem ler conteudo de documentos pessoais."""
    texto = normalizar_nome(Path(nome).stem)
    regras = (
        ("Smart File Organizer", ("smart file organizer", "leitura segura", "organizar downloads", "homologacao sfo")),
        ("Aulas", ("aula", "aulas", "curso", "cursos", "treinamento", "hashtag", "exercicio", "desafio", "power bi", "powerbi", "apostila", "material didatico", "certificado")),
        ("Curriculos", ("curriculo", "curriculum", "cv", "carta de apresentacao")),
        ("Documentos pessoais", ("reservista", "identidade", "cpf", "rg", "certidao", "passaporte")),
        ("Financeiro", ("nota fiscal", "boleto", "fatura", "recibo", "extrato")),
        ("Pets", ("pet", "pets", "cachorro", "caes", "gato", "gatos", "veterinario", "american bully")),
        ("Ferramentas", ("chatgpt", "anaconda", "vscode", "visual studio code")),
    )
    for assunto, termos in regras:
        if any(" " + termo + " " in texto for termo in termos):
            return assunto
    return None


def destino_assunto(nome, categoria, assunto=None):
    tipo = "Fotos" if categoria == "Imagens" else categoria
    escolhido = assunto if assunto is not None else sugerir_assunto(nome)
    if escolhido is None or escolhido.casefold() == tipo.casefold():
        return f"Assuntos/{tipo}"
    if not assunto_seguro(escolhido):
        raise ValueError("Use um assunto de ate 60 caracteres: letras, numeros, espacos, hifen ou sublinhado.")
    return f"Assuntos/{escolhido}/{tipo}"


def validar_categoria_assunto(caminho, tipo):
    partes = caminho.split("/")
    tipo = "Fotos" if tipo == "Imagens" else tipo
    return (
        len(partes) in (2, 3) and partes[0] == "Assuntos"
        and partes[-1] == tipo
        and (len(partes) == 2 or assunto_seguro(partes[1]))
    )


def validar_item(item, modo):
    if not nome_seguro(item.nome):
        raise ValueError("Nome de arquivo invalido.")
    ext = Path(item.nome).suffix.casefold()
    if modo in {"organizar", "assunto"}:
        tipo = CATEGORIA_PERMITIDA.get(ext)
        if not tipo or item.referencia:
            raise ValueError("Categoria nao permitida.")
        if modo == "organizar" and item.categoria != tipo:
            raise ValueError("Categoria nao permitida.")
        if modo == "assunto" and not validar_categoria_assunto(item.categoria, tipo):
            raise ValueError("Pasta de assunto invalida.")
    elif modo == "quarentena":
        if (
            item.categoria != "Possiveis_exclusoes" or ext not in EXT_COPIAS
            or not nome_seguro(item.referencia)
            or item.nome.casefold() == item.referencia.casefold()
            or Path(item.referencia).suffix.casefold() not in EXT_COPIAS
            or not re.fullmatch(r"[0-9a-f]{64}", item.sha256)
        ):
            raise ValueError("Copia ou referencia invalida.")
    else:
        raise ValueError("Modo invalido.")


def validar_sessao(sessao):
    raiz = pasta_downloads()
    if sessao.parent != raiz or not re.fullmatch(REGEX_SESSAO, sessao.name):
        raise ValueError("Escolha uma pasta de sessao criada pelo Smart File Organizer.")
    for pasta in (sessao, sessao / CONTROLE, sessao / CONTROLE / "backup"):
        validar_pasta(pasta)
    marcador = sessao / CONTROLE / "sessao.txt"
    esperado = hashlib.sha256(("SFO-V3\n" + sessao.name + "\n").encode()).hexdigest()
    verificar_hash(marcador, esperado)
    info_arquivo(sessao / CONTROLE / BANCO)
    info_arquivo(sessao / CONTROLE / "sessao.lock")
    return raiz


def sessoes_validas(modo):
    raiz = pasta_downloads()
    prefixo = "SFO_Quarentena_" if modo == "quarentena" else "SFO_Organizados_"
    validas = []
    for pasta in raiz.iterdir():
        if pasta.name.startswith(prefixo) and re.fullmatch(REGEX_SESSAO, pasta.name):
            try:
                validar_sessao(pasta)
                validas.append(pasta)
            except (OSError, ValueError, ItemIgnorado):
                continue
    return sorted(validas, key=lambda p: p.name, reverse=True)


def destino_inicial(modo):
    validas = sessoes_validas(modo)
    # Uma unica sessao conhecida: reutilizar, com destino visivel na previa.
    # Se houver varias, escolher a mais recente e permitir trocar antes de confirmar.
    return validas[0] if validas else pasta_downloads() / nome_sessao(modo)


def escrever_novo(caminho, dados):
    with caminho.open("xb") as arquivo:
        arquivo.write(dados)
        arquivo.flush()
        os.fsync(arquivo.fileno())


@contextmanager
def bloquear_sessao(sessao):
    validar_sessao(sessao)
    with (sessao / CONTROLE / "sessao.lock").open("r+b") as arquivo:
        arquivo.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            arquivo.seek(0)
            if os.name == "nt":
                msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(arquivo.fileno(), fcntl.LOCK_UN)


def abrir_banco(sessao):
    validar_sessao(sessao)
    conexao = sqlite3.connect(sessao / CONTROLE / BANCO)
    conexao.execute("PRAGMA synchronous=FULL")
    return conexao


def criar_sessao(sessao, itens):
    raiz = pasta_downloads()
    if sessao.parent != raiz or not re.fullmatch(REGEX_SESSAO, sessao.name):
        raise ValueError("Destino invalido.")
    sessao.mkdir(exist_ok=False)
    controle = sessao / CONTROLE
    controle.mkdir()
    (controle / "backup").mkdir()
    escrever_novo(controle / "sessao.txt", ("SFO-V3\n" + sessao.name + "\n").encode())
    escrever_novo(controle / "sessao.lock", b"0")
    escrever_novo(controle / BANCO, b"")
    with closing(abrir_banco(sessao)) as conexao, conexao:
        conexao.executescript("""
            CREATE TABLE itens (
                nome TEXT PRIMARY KEY, categoria TEXT NOT NULL,
                tamanho INTEGER NOT NULL, referencia TEXT NOT NULL,
                sha256 TEXT NOT NULL, estado TEXT NOT NULL
            );
            CREATE TABLE historico (
                id INTEGER PRIMARY KEY, nome TEXT NOT NULL,
                estado TEXT NOT NULL, detalhe TEXT NOT NULL,
                data_hora_utc TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)


def registrar(conexao, item, digest):
    with conexao:
        conexao.execute(
            "INSERT INTO itens VALUES (?, ?, ?, ?, ?, 'PREPARANDO')",
            (item.nome, item.categoria, item.tamanho, item.referencia, digest),
        )
        conexao.execute(
            "INSERT INTO historico(nome,estado,detalhe) VALUES (?, 'PREPARANDO', ?)",
            (item.nome, "SHA-256 calculado; preparando backup."),
        )


def garantir_categoria(sessao, categoria):
    validar_sessao(sessao)
    pasta = sessao
    for parte in categoria.split("/"):
        if not assunto_seguro(parte):
            raise ValueError("Componente de pasta invalido.")
        validar_pasta(pasta)
        pasta = pasta / parte
        try:
            pasta.mkdir(exist_ok=False)
        except FileExistsError:
            pass
        validar_pasta(pasta)


def preparar_backup(conexao, sessao, item, digest, backup, origem):
    anterior = conexao.execute("""
        SELECT nome,categoria,tamanho,referencia,sha256,estado
        FROM itens WHERE nome = ? COLLATE NOCASE
    """, (item.nome,)).fetchone()
    if anterior is None:
        verificar_ausencia(backup)
        registrar(conexao, item, digest)
        return False

    # Uma copia ja restaurada pode voltar a mesma sessao se os dados e
    # o backup existente forem exatamente os mesmos. Nao sobrescrever.
    nome, cat_anterior, tamanho, ref_anterior, hash_anterior, estado_anterior = anterior
    if (nome, tamanho, hash_anterior) != (item.nome, item.tamanho, digest) or estado_anterior not in {"RESTAURADO", "NAO_MOVIDO"}:
        raise OSError("Nome ja registrado nesta sessao; escolha outro destino ou revise manualmente.")
    # O item pode ser classificado em outro assunto APOS ser restaurado.
    _, destino_anterior, _ = caminhos_item(sessao, nome, cat_anterior, ref_anterior, hash_anterior)
    verificar_ausencia(destino_anterior)
    verificar_hash(backup, digest)
    verificar_hash(origem, digest, item.assinatura, proteger=True)
    with conexao:
        conexao.execute(
            "UPDATE itens SET categoria=?, referencia=?, estado='PREPARANDO' WHERE nome=?",
            (item.categoria, item.referencia, item.nome)
        )
        conexao.execute(
            "INSERT INTO historico(nome,estado,detalhe) VALUES (?, 'PREPARANDO', ?)",
            (item.nome, f"Backup verificado novamente. Destino anterior: {cat_anterior}; novo: {item.categoria}.")
        )
    return True


def transicao(conexao, nome, estado, detalhe=""):
    with conexao:
        conexao.execute("UPDATE itens SET estado=? WHERE nome=?", (estado, nome))
        conexao.execute(
            "INSERT INTO historico(nome,estado,detalhe) VALUES (?, ?, ?)",
            (nome, estado, detalhe),
        )


def caminhos_item(sessao, nome, categoria, referencia, digest):
    raiz = validar_sessao(sessao)
    modo = "quarentena" if sessao.name.startswith("SFO_Quarentena_") else ("assunto" if categoria.startswith("Assuntos/") else "organizar")
    validar_item(ItemPlano(nome, categoria, 0, (), referencia, (), digest), modo)
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Hash registrado invalido.")
    validar_pasta(sessao / categoria)
    return raiz / nome, sessao / categoria / nome, sessao / CONTROLE / "backup" / nome


def copiar_backup(origem, backup, esperado, assinatura_origem):
    validar_pasta(origem.parent)
    validar_pasta(backup.parent)
    verificar_hash(origem, esperado, assinatura_origem, proteger=True)
    sha = hashlib.sha256()
    with origem.open("rb") as fonte:
        if assinatura(os.fstat(fonte.fileno())) != assinatura_origem:
            raise OSError("Arquivo mudou antes do backup.")
        with backup.open("xb") as destino:
            while True:
                bloco = fonte.read(1024 * 1024)
                if not bloco:
                    break
                destino.write(bloco)
                sha.update(bloco)
            destino.flush()
            os.fsync(destino.fileno())
        if assinatura(os.fstat(fonte.fileno())) != assinatura_origem:
            raise OSError("Arquivo mudou durante o backup.")
    if sha.hexdigest() != esperado:
        raise OSError("Backup com conteudo divergente.")
    verificar_hash(backup, esperado)
    verificar_hash(origem, esperado, assinatura_origem, proteger=True)


def mover_windows(origem, destino, digest, assinatura_origem=None):
    if os.name != "nt":
        raise OSError("Movimentacao real disponivel somente no Windows.")
    validar_pasta(origem.parent)
    validar_pasta(destino.parent)
    verificar_hash(origem, digest, assinatura_origem, proteger=True)
    verificar_ausencia(destino)
    # Windows: os.rename nao substitui um destino existente.
    # Na mesma unidade, preserva o arquivo e seus metadados.
    os.rename(origem, destino)
    verificar_hash(destino, digest, assinatura_origem)
    verificar_ausencia(origem)


def estado(caminho, digest):
    try:
        verificar_hash(caminho, digest)
        return "VALIDO"
    except FileNotFoundError:
        return "AUSENTE"
    except (OSError, ValueError, ItemIgnorado):
        return "INDETERMINADO"


def reconciliar(conexao, sessao):
    linhas = conexao.execute("""
        SELECT nome,categoria,referencia,sha256,estado
        FROM itens WHERE estado IN ('PREPARANDO','MOVENDO','RESTAURANDO')
    """).fetchall()
    for nome, categoria, referencia, digest, atual in linhas:
        if atual == "PREPARANDO":
            transicao(conexao, nome, "BLOQUEADO", "Interrupcao antes da movimentacao; backup pode estar incompleto.")
            continue
        try:
            origem, destino, backup = caminhos_item(sessao, nome, categoria, referencia, digest)
            a, b, c = estado(origem, digest), estado(destino, digest), estado(backup, digest)
            if c != "VALIDO":
                novo = "REVISAO_NECESSARIA"
            elif a == "AUSENTE" and b == "VALIDO":
                novo = "MOVIDO"
            elif a == "VALIDO" and b == "AUSENTE":
                novo = "RESTAURADO" if atual == "RESTAURANDO" else "NAO_MOVIDO"
            else:
                novo = "REVISAO_NECESSARIA"
            transicao(conexao, nome, novo, f"Reconciliacao: origem={a}, organizado={b}, backup={c}")
        except (OSError, ValueError, ItemIgnorado) as erro:
            transicao(conexao, nome, "REVISAO_NECESSARIA", str(erro))


def executar_plano(sessao, itens, modo):
    raiz = pasta_downloads()
    if not itens or len(itens) > MAX_ARQUIVOS:
        raise ValueError(f"Selecione de 1 a {MAX_ARQUIVOS} arquivos.")
    if sum(item.tamanho for item in itens) > MAX_BYTES:
        raise ValueError("Limite de 5 GB por lote, para permitir backup verificado.")
    if len({item.nome.casefold() for item in itens}) != len(itens):
        raise ValueError("Nomes repetidos no plano.")
    for item in itens:
        validar_item(item, modo)
    nomes = {item.nome.casefold() for item in itens}
    if modo == "quarentena" and any(item.referencia.casefold() in nomes for item in itens):
        raise ValueError("Uma referencia nao pode ser movimentada junto das suas copias.")
    if shutil.disk_usage(raiz).free < sum(item.tamanho for item in itens) + 20_000_000:
        raise OSError("Espaco livre insuficiente para o backup local.")
    if sessao.name.startswith("SFO_Quarentena_") != (modo == "quarentena"):
        raise ValueError("Tipo de sessao incorreto.")

    try:
        sessao.lstat()
    except FileNotFoundError:
        criar_sessao(sessao, itens)
    else:
        validar_sessao(sessao)

    concluidos, falhas = 0, []
    with bloquear_sessao(sessao), closing(abrir_banco(sessao)) as conexao:
        reconciliar(conexao, sessao)
        for item in itens:
            registrado = False
            try:
                validar_sessao(sessao)
                origem = raiz / item.nome
                info = info_arquivo(origem, proteger=True)
                if assinatura(info) != item.assinatura or info.st_size != item.tamanho:
                    raise OSError("Arquivo alterado depois da previa.")
                digest = hash_seguro(origem, info)
                if modo == "quarentena":
                    if digest != item.sha256:
                        raise OSError("Copia alterada depois da previa.")
                    verificar_hash(raiz / item.referencia, digest, item.assinatura_ref, proteger=True)
                garantir_categoria(sessao, item.categoria)
                origem, destino, backup = caminhos_item(sessao, item.nome, item.categoria, item.referencia, digest)
                verificar_ausencia(destino)
                reutilizou = preparar_backup(conexao, sessao, item, digest, backup, origem)
                registrado = True
                if not reutilizou:
                    copiar_backup(origem, backup, digest, item.assinatura)
                else:
                    verificar_hash(backup, digest)
                    verificar_hash(origem, digest, item.assinatura, proteger=True)
                if modo == "quarentena":
                    verificar_hash(raiz / item.referencia, digest, item.assinatura_ref, proteger=True)
                transicao(conexao, item.nome, "MOVENDO", "Backup validado; movimento pendente.")
                validar_sessao(sessao)
                verificar_hash(backup, digest)
                if modo == "quarentena":
                    verificar_hash(raiz / item.referencia, digest, item.assinatura_ref, proteger=True)
                mover_windows(origem, destino, digest, item.assinatura)
                transicao(conexao, item.nome, "MOVIDO")
                concluidos += 1
            except Exception as erro:
                falhas.append(f"{item.nome}: {erro}")
                if registrado:
                    reconciliar(conexao, sessao)
                else:
                    with conexao:
                        conexao.execute(
                            "INSERT INTO historico(nome,estado,detalhe) VALUES (?, 'BLOQUEADO', ?)",
                            (item.nome, str(erro)),
                        )
    return concluidos, falhas


def listar_restauraveis(sessao):
    with bloquear_sessao(sessao), closing(abrir_banco(sessao)) as conexao:
        reconciliar(conexao, sessao)
        return conexao.execute(
            "SELECT nome,categoria,tamanho FROM itens WHERE estado='MOVIDO' ORDER BY nome"
        ).fetchall()


def restaurar(sessao, nomes):
    concluidos, falhas = 0, []
    with bloquear_sessao(sessao), closing(abrir_banco(sessao)) as conexao:
        reconciliar(conexao, sessao)
        for nome in nomes:
            try:
                linha = conexao.execute(
                    "SELECT categoria,referencia,sha256,estado FROM itens WHERE nome=?", (nome,)
                ).fetchone()
                if not linha or linha[3] != "MOVIDO":
                    raise OSError("Nao ha movimentacao concluida para restaurar.")
                categoria, referencia, digest, _ = linha
                origem, destino, backup = caminhos_item(sessao, nome, categoria, referencia, digest)
                info = verificar_hash(destino, digest, proteger=True)
                verificar_hash(backup, digest)
                verificar_ausencia(origem)
                transicao(conexao, nome, "RESTAURANDO")
                mover_windows(destino, origem, digest, assinatura(info))
                transicao(conexao, nome, "RESTAURADO")
                concluidos += 1
            except Exception as erro:
                falhas.append(f"{nome}: {erro}")
                reconciliar(conexao, sessao)
                with conexao:
                    conexao.execute(
                        "INSERT INTO historico(nome,estado,detalhe) VALUES (?, 'FALHA_RESTAURACAO', ?)",
                        (nome, str(erro)),
                    )
    return concluidos, falhas


def tamanho_legivel(valor):
    for unidade in ("B", "KB", "MB", "GB"):
        if valor < 1000 or unidade == "GB":
            return f"{valor:.0f} {unidade}" if unidade == "B" else f"{valor:.2f} {unidade}"
        valor /= 1000


def abrir_organizador_downloads(parent, ao_mudar=None):
    if os.name != "nt":
        messagebox.showwarning("Downloads", "Este fluxo real foi limitado ao Windows.", parent=parent)
        return
    try:
        raiz = pasta_downloads()
    except (OSError, ValueError, ItemIgnorado) as erro:
        messagebox.showerror("Downloads", str(erro), parent=parent)
        return

    janela = tk.Toplevel(parent)
    janela.title("Smart File Organizer - V3.1 | Downloads")
    janela.geometry("1100x690")
    janela.minsize(780, 520)
    janela.configure(bg="#0f172a")
    janela.transient(parent)
    janela.grab_set()
    fila = Queue()
    ocupado = False
    itens_por_linha = {}
    modo_atual = ""
    sessao_atual = None
    controles = []
    incluir_extras = tk.BooleanVar(value=False)
    destinos_escolhidos = {}

    def fechar():
        if ocupado:
            messagebox.showinfo("Aguarde", "A operacao em andamento precisa terminar.", parent=janela)
            return
        janela.destroy()

    janela.protocol("WM_DELETE_WINDOW", fechar)

    rodape = tk.Frame(janela, bg="#0f172a")
    rodape.pack(side="bottom", fill="x", padx=18, pady=14)
    ttk.Button(rodape, text="Fechar", command=fechar).pack(side="right")
    status = tk.Label(rodape, text="", fg="#38bdf8", bg="#0f172a", anchor="w", justify="left")
    status.pack(side="left", fill="x", expand=True)

    cab = tk.Frame(janela, bg="#0f172a")
    cab.pack(fill="x", padx=18, pady=(18, 8))
    tk.Label(cab, text="Organizacao controlada de Downloads", font=("Segoe UI", 20, "bold"),
             fg="white", bg="#0f172a").pack(anchor="w")
    tk.Label(cab, text=str(raiz), fg="#cbd5e1", bg="#0f172a").pack(anchor="w", pady=(5, 0))
    tk.Label(cab, text="Somente arquivos soltos. Subpastas intactas. Nada sera excluido permanentemente.",
             fg="#cbd5e1", bg="#0f172a", justify="left", wraplength=730).pack(anchor="w", pady=(5, 0))

    barra = tk.Frame(janela, bg="#0f172a")
    barra.pack(fill="x", padx=18, pady=8)
    resumo = tk.Label(janela, text="", fg="#38bdf8", bg="#0f172a", anchor="w", justify="left", wraplength=730)
    resumo.pack(fill="x", padx=18, pady=(0, 8))
    quadro = tk.Frame(janela, bg="#0f172a")
    quadro.pack(fill="both", expand=True, padx=18)
    tabela = ttk.Treeview(quadro, columns=("arquivo", "destino", "tamanho", "ref"),
                         show="headings", selectmode="extended")
    for coluna, titulo, largura in (
        ("arquivo", "Arquivo solto", 290), ("destino", "Pasta de destino", 290),
        ("tamanho", "Tamanho", 90), ("ref", "Referencia preservada", 260),
    ):
        tabela.heading(coluna, text=titulo)
        tabela.column(coluna, width=largura, anchor="w")
    vertical = ttk.Scrollbar(quadro, orient="vertical", command=tabela.yview)
    horizontal = ttk.Scrollbar(quadro, orient="horizontal", command=tabela.xview)
    tabela.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    tabela.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    quadro.rowconfigure(0, weight=1)
    quadro.columnconfigure(0, weight=1)

    def selecionar(evento=None):
        if ocupado:
            return
        selecionados = [itens_por_linha[k] for k in tabela.selection() if k in itens_por_linha]
        status.config(text=f"Selecionados: {len(selecionados)} | "
                           f"{tamanho_legivel(sum(i.tamanho for i in selecionados))} | "
                           f"Limite: {MAX_ARQUIVOS} arquivos e 5 GB por lote")

    def atualizar_botoes():
        for b in controles:
            b.configure(state="disabled" if ocupado else "normal")
        mover.configure(state="normal" if not ocupado and itens_por_linha else "disabled")
        todos.configure(state="normal" if not ocupado and itens_por_linha else "disabled")
        extras.configure(state="normal" if not ocupado and modo_atual in {"organizar", "assunto"} else "disabled")
        definir_assunto.configure(state="normal" if not ocupado and modo_atual == "assunto" and itens_por_linha else "disabled")

    def tarefa(funcao, callback, mensagem):
        nonlocal ocupado
        if ocupado:
            return
        ocupado = True
        status.config(text=mensagem)
        atualizar_botoes()

        def trabalhar():
            try:
                fila.put((True, funcao()))
            except Exception as erro:
                fila.put((False, str(erro)))

        def conferir():
            nonlocal ocupado
            try:
                ok, resultado = fila.get_nowait()
            except Empty:
                janela.after(100, conferir)
                return
            ocupado = False
            atualizar_botoes()
            if ok:
                callback(resultado)
            else:
                status.config(text="Operacao interrompida; verifique a sessao.")
                messagebox.showerror("Downloads", resultado, parent=janela)

        threading.Thread(target=trabalhar, daemon=False).start()
        janela.after(100, conferir)

    def limpar_tabela():
        itens_por_linha.clear()
        filhos = tabela.get_children()
        if filhos:
            tabela.delete(*filhos)

    def carregar(modo):
        nonlocal modo_atual, sessao_atual
        if ocupado:
            return
        limpar_tabela()
        modo_atual = modo
        chave_destino = "quarentena" if modo == "quarentena" else "organizar"
        sessao_atual = destinos_escolhidos.get(chave_destino) or destino_inicial(modo)
        destinos_escolhidos[chave_destino] = sessao_atual
        resumo.config(text="Preparando previa; nada sera movido.")
        incluir = incluir_extras.get() if modo in {"organizar", "assunto"} else False

        def apresentar(resultado):
            itens, ignorados, erros = resultado
            for item in itens:
                chave = tabela.insert("", "end", values=(
                    item.nome, item.categoria, tamanho_legivel(item.tamanho), item.referencia or "-"
                ))
                itens_por_linha[chave] = item
            descricao = {"organizar": "Organizacao por categoria", "assunto": "Organizacao por assunto e tipo (sugestoes pelo nome)", "quarentena": "Possiveis exclusoes - apenas copias identicas"}[modo]
            resumo.config(text=f"{descricao} | {len(itens)} candidatos | {ignorados} itens ignorados | {len(erros)} erros\n"
                               f"Destino: {sessao_atual.name} (reutilizado quando existente)\n"
                               "Clique em Selecionar todos ou use Ctrl + clique para revisar a selecao.")
            atualizar_botoes()
            selecionar()
            if erros:
                messagebox.showwarning("Analise parcial", "\n".join(erros[:5]), parent=janela)

        tarefa(lambda: previa(modo, incluir), apresentar, "Analisando arquivos soltos...")

    def selecionar_todos():
        if ocupado or not itens_por_linha:
            return
        itens = list(itens_por_linha.items())
        chaves = []
        tamanho = 0
        for chave, item in itens:
            if len(chaves) >= MAX_ARQUIVOS:
                break
            if tamanho + item.tamanho > MAX_BYTES:
                continue
            chaves.append(chave)
            tamanho += item.tamanho
        if not chaves:
            messagebox.showwarning("Selecao", "Nenhum arquivo cabe no limite do lote.", parent=janela)
            return
        tabela.selection_set(chaves)
        selecionar()
        if len(chaves) != len(itens):
            messagebox.showinfo(
                "Limite do lote",
                f"Foram selecionados {len(chaves)} de {len(itens)} candidatos. "
                "Depois voce pode repetir na mesma pasta de destino.",
                parent=janela
            )

    def trocar_destino():
        if ocupado or not modo_atual:
            return
        escolhida = filedialog.askdirectory(
            parent=janela, initialdir=str(raiz), mustexist=True,
            title="Escolha uma sessao existente do mesmo tipo"
        )
        if not escolhida:
            return
        sessao = Path(escolhida).absolute()
        try:
            validar_sessao(sessao)
            if sessao.name.startswith("SFO_Quarentena_") != (modo_atual == "quarentena"):
                raise ValueError("Escolha uma sessao do mesmo tipo da previa.")
        except (OSError, ValueError, ItemIgnorado) as erro:
            messagebox.showerror("Destino", str(erro), parent=janela)
            return
        chave = "quarentena" if modo_atual == "quarentena" else "organizar"
        destinos_escolhidos[chave] = sessao
        carregar(modo_atual)

    def alternar_extras():
        if ocupado or modo_atual not in {"organizar", "assunto"}:
            return
        if incluir_extras.get() and not messagebox.askyesno(
            "Codigo e instaladores",
            "Inclui arquivos de codigo e instaladores soltos. Mover codigo pode quebrar "
            "referencias de projetos que dependam da localizacao atual. "
            "Selecione apenas copias realmente avulsas. Deseja exibi-las?",
            parent=janela
        ):
            incluir_extras.set(False)
        carregar(modo_atual)

    def novo_destino():
        if ocupado or not modo_atual:
            return
        chave = "quarentena" if modo_atual == "quarentena" else "organizar"
        destinos_escolhidos[chave] = raiz / nome_sessao(modo_atual)
        carregar(modo_atual)

    def editar_assunto():
        if ocupado or modo_atual != "assunto":
            return
        chaves = [chave for chave in tabela.selection() if chave in itens_por_linha]
        if not chaves:
            messagebox.showinfo("Assunto", "Selecione uma ou mais linhas para definir o assunto.", parent=janela)
            return
        assunto = simpledialog.askstring(
            "Definir assunto", "Nome da pasta de assunto (ex.: Aulas, Fotos, Aurevitta):",
            parent=janela
        )
        if assunto is None:
            return
        assunto = assunto.strip()
        if not assunto_seguro(assunto):
            messagebox.showwarning("Assunto", "Use letras, numeros, espacos, hifen ou sublinhado.", parent=janela)
            return
        for chave in chaves:
            item = itens_por_linha[chave]
            categoria = CATEGORIA_PERMITIDA[Path(item.nome).suffix.casefold()]
            novo = replace(item, categoria=destino_assunto(item.nome, categoria, assunto))
            itens_por_linha[chave] = novo
            tabela.item(chave, values=(novo.nome, novo.categoria, tamanho_legivel(novo.tamanho), novo.referencia or "-"))
        selecionar()

    def movimentar():
        if ocupado or sessao_atual is None:
            return
        itens = [itens_por_linha[k] for k in tabela.selection() if k in itens_por_linha]
        if not itens or len(itens) > MAX_ARQUIVOS or sum(i.tamanho for i in itens) > MAX_BYTES:
            messagebox.showwarning("Selecao", "Escolha de 1 a 100 arquivos, ate 5 GB no total.", parent=janela)
            return
        sessao = sessao_atual
        modo = modo_atual
        detalhes = "\n".join(i.nome + " -> " + i.categoria for i in itens[:10])
        if len(itens) > 10:
            detalhes += f"\n... e mais {len(itens) - 10} selecionados na tabela."
        if not messagebox.askyesno(
            "Confirmar movimentacao REAL",
            f"Mover {len(itens)} arquivos selecionados ({tamanho_legivel(sum(i.tamanho for i in itens))}) dentro de Downloads?\n\n"
            f"{detalhes}\n\nDestino: {sessao}\n\n"
            "Uma copia de seguranca local sera criada e conferida antes de cada movimento. "
            "Ela nao substitui um backup externo. Nada sera excluido. "
            "Nao execute se os arquivos estiverem abertos ou sem backup dos dados importantes.",
            parent=janela,
        ):
            return

        limpar_tabela()
        if ao_mudar:
            ao_mudar()

        def concluir(resultado):
            qtd, falhas = resultado
            if ao_mudar:
                ao_mudar()
            texto = f"Arquivos movimentados: {qtd}\nFalhas: {len(falhas)}\n\nPasta: {sessao}"
            if falhas:
                texto += "\n\n" + "\n".join(falhas[:5])
                messagebox.showwarning("Movimentacao parcial", texto, parent=janela)
            else:
                messagebox.showinfo("Movimentacao concluida", texto, parent=janela)
            carregar(modo)
        tarefa(lambda: executar_plano(sessao, itens, modo), concluir, "Criando backups e movimentando a selecao...")

    def retomar():
        if ocupado:
            return
        escolhida = filedialog.askdirectory(
            parent=janela, initialdir=str(raiz), mustexist=True,
            title="Escolha uma pasta SFO_Organizados ou SFO_Quarentena"
        )
        if not escolhida:
            return
        sessao = Path(escolhida).absolute()

        def apresentar(linhas):
            if not linhas:
                status.config(text="Nenhum movimento concluido para restaurar nesta sessao.")
                messagebox.showinfo("Restauracao", "Nenhum movimento concluido disponivel. Estados ambiguos exigem revisao manual.", parent=janela)
                return
            nomes = [linha[0] for linha in linhas]
            if not messagebox.askyesno(
                "Restaurar sessao",
                f"Devolver {len(nomes)} arquivos para Downloads?\n\n"
                + "\n".join(nomes[:10]) +
                "\n\nArquivos existentes nao serao sobrescritos. Os backups permanecem.",
                parent=janela
            ):
                selecionar()
                return
            limpar_tabela()
            if ao_mudar:
                ao_mudar()

            def concluir(resultado):
                qtd, falhas = resultado
                if ao_mudar:
                    ao_mudar()
                texto = f"Restaurados: {qtd}\nFalhas: {len(falhas)}"
                if falhas:
                    messagebox.showwarning("Restauracao parcial", texto + "\n" + "\n".join(falhas[:5]), parent=janela)
                else:
                    messagebox.showinfo("Restauracao", texto, parent=janela)
                carregar(modo_atual or "organizar")

            tarefa(lambda: restaurar(sessao, nomes), concluir, "Verificando backups e restaurando...")

        tarefa(lambda: listar_restauraveis(sessao), apresentar, "Verificando historico da sessao...")

    for texto, comando in (
        ("Previa por assunto", lambda: carregar("assunto")),
        ("Previa por categoria", lambda: carregar("organizar")),
        ("Previa possiveis exclusoes", lambda: carregar("quarentena")),
        ("Restaurar sessao", retomar),
    ):
        b = ttk.Button(barra, text=texto, command=comando)
        b.pack(side="left", padx=(0, 8))
        controles.append(b)
    mover = ttk.Button(barra, text="Mover selecionados", command=movimentar)
    mover.pack(side="right")
    controles.append(mover)
    acoes = tk.Frame(cab, bg="#0f172a")
    acoes.pack(fill="x", pady=(8, 0))
    todos = ttk.Button(acoes, text="Selecionar todos", command=selecionar_todos)
    todos.pack(side="left", padx=(0, 8))
    destino = ttk.Button(acoes, text="Escolher destino existente", command=trocar_destino)
    destino.pack(side="left", padx=(0, 8))
    novo = ttk.Button(acoes, text="Nova pasta", command=novo_destino)
    novo.pack(side="left", padx=(0, 8))
    definir_assunto = ttk.Button(acoes, text="Definir assunto", command=editar_assunto)
    definir_assunto.pack(side="left", padx=(0, 8))
    extras = ttk.Checkbutton(
        acoes, text="Incluir codigo e instaladores avulsos",
        variable=incluir_extras, command=alternar_extras,
    )
    extras.pack(side="left")
    controles.extend([todos, destino, novo, definir_assunto, extras])
    tabela.bind("<<TreeviewSelect>>", selecionar)
    carregar("assunto")


if __name__ == "__main__":
    raiz_tk = tk.Tk()
    raiz_tk.withdraw()
    abrir_organizador_downloads(raiz_tk)
    if raiz_tk.winfo_children():
        raiz_tk.wait_window(raiz_tk.winfo_children()[0])
    raiz_tk.destroy()
