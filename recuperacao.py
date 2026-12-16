import sqlite3

from pathlib import Path
from contextlib import closing
from banco import BANCO
from main import calcular_hash
from operacoes import mover_com_historico

BASE = Path(__file__).resolve().parent
QUARENTENA = BASE / "quarentena"
PASTA_TESTE = BASE / "arquivos_teste"


def planejar_restauracao():

    plano = []

    with closing(sqlite3.connect(BANCO)) as conexao:

        for arquivo in sorted(QUARENTENA.rglob("*")):

            if not arquivo.is_file() or arquivo.is_symlink():
                continue

            registro = conexao.execute("""
                SELECT origem, destino, hash_arquivo,
                       operacao, status
                FROM movimentacoes
                WHERE origem = ? OR destino = ?
                ORDER BY id DESC
                LIMIT 1
            """, (str(arquivo), str(arquivo))).fetchone()

            if not registro:
                raise OSError(f"Arquivo sem historico: {arquivo.name}")

            origem, destino, hash_original, operacao, status = registro

            if operacao != "QUARENTENA" or status != "CONCLUIDO":
                raise OSError(f"Historico inconsistente: {arquivo.name}")

            caminho_original = Path(origem)
            caminho_esperado = PASTA_TESTE / arquivo.relative_to(QUARENTENA)

            if (
                Path(destino) != arquivo
                or caminho_original != caminho_esperado
            ):
                raise OSError("Caminho original invalido.")

            plano.append((arquivo, caminho_original, hash_original))

    return plano


def executar_restauracao(plano):

    restaurados = 0
    falhas = []

    for arquivo, destino, hash_original in plano:

        try:

            if calcular_hash(arquivo) != hash_original:
                raise OSError("Conteudo do arquivo alterado.")

            mover_com_historico(
                arquivo,
                destino,
                "RESTAURACAO",
                hash_original
            )

            restaurados += 1

        except OSError as erro:
            falhas.append(str(erro))

    return restaurados, falhas


if __name__ == "__main__":

    plano = planejar_restauracao()

    for arquivo, destino, hash_original in plano:
        print(f"Disponivel para restauracao: {arquivo.name}")

    print(f"Total: {len(plano)}")