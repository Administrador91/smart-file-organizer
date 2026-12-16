import sqlite3
from contextlib import closing
from pathlib import Path

from analise import analisar_pasta
from banco import BANCO
from main import calcular_hash
from operacoes import mover_com_historico

BASE = Path(__file__).resolve().parent
PASTA_TESTE = BASE / "arquivos_teste"
ORGANIZADOS = BASE / "organizados"


def planejar_organizacao():
    """Cria uma lista de movimentos, sem modificar os arquivos."""
    resultados, erros = analisar_pasta(PASTA_TESTE)

    if erros:
        raise OSError("Existem erros na analise dos arquivos.")

    if any(item["status"] == "DUPLICADO" for item in resultados):
        raise OSError(
            "Existem duplicados. Envie-os para a quarentena primeiro."
        )

    plano = []

    for item in resultados:
        origem = PASTA_TESTE / item["nome"]
        destino = ORGANIZADOS / item["categoria"] / item["nome"]

        plano.append((origem, destino, item["hash"]))

    return plano


def executar_plano(plano, operacao):
    """Executa um plano confirmado pela interface e registra o resultado."""
    movidos = 0
    falhas = []

    for origem, destino, hash_original in plano:
        try:
            if not origem.is_file() or origem.is_symlink():
                raise OSError("Arquivo de origem invalido.")

            if calcular_hash(origem) != hash_original:
                raise OSError("Conteudo alterado.")

            mover_com_historico(
                origem,
                destino,
                operacao,
                hash_original
            )

            movidos += 1

        except OSError as erro:
            falhas.append(f"{origem.name}: {erro}")

    return movidos, falhas


def executar_organizacao(plano):
    return executar_plano(plano, "ORGANIZACAO")


def planejar_reversao():
    """Usa a ultima operacao registrada para conferir o caminho original."""
    plano = []

    with closing(sqlite3.connect(BANCO)) as conexao:

        for arquivo in sorted(ORGANIZADOS.rglob("*")):

            if not arquivo.is_file() or arquivo.is_symlink():
                continue

            relativo = arquivo.relative_to(ORGANIZADOS)

            if len(relativo.parts) < 2:
                raise OSError(f"Arquivo fora da estrutura: {arquivo.name}")

            registro = conexao.execute("""
                SELECT origem, destino, hash_arquivo, operacao, status
                FROM movimentacoes
                WHERE origem = ? OR destino = ?
                ORDER BY id DESC
                LIMIT 1
            """, (str(arquivo), str(arquivo))).fetchone()

            if not registro:
                raise OSError(f"Arquivo sem historico: {arquivo.name}")

            origem, destino, hash_original, operacao, status = registro

            if operacao != "ORGANIZACAO" or status != "CONCLUIDO":
                raise OSError(f"Historico inconsistente: {arquivo.name}")

            caminho_original = Path(origem)
            caminho_esperado = PASTA_TESTE / Path(*relativo.parts[1:])

            if (
                Path(destino) != arquivo
                or caminho_original != caminho_esperado
                or not hash_original
            ):
                raise OSError(f"Registro invalido: {arquivo.name}")

            plano.append((arquivo, caminho_original, hash_original))

    return plano


def executar_reversao(plano):
    return executar_plano(plano, "DESFAZER_ORGANIZACAO")


if __name__ == "__main__":
    try:
        plano = planejar_organizacao()

        for origem, destino, hash_original in plano:
            print(f"{origem.name} -> {destino.relative_to(BASE)}")

        print(f"Arquivos selecionados: {len(plano)}")
        print("Nenhum arquivo foi movimentado.")

    except (OSError, sqlite3.Error) as erro:
        print(str(erro))
        print("Nenhum arquivo foi movimentado.")
