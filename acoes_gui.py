from pathlib import Path
from analise import analisar_pasta
from main import calcular_hash
from operacoes import mover_com_historico

BASE = Path(__file__).resolve().parent
PASTA_TESTE = BASE / "arquivos_teste"
QUARENTENA = BASE / "quarentena"


def planejar_quarentena():

    resultados, erros = analisar_pasta(PASTA_TESTE)

    if erros:
        raise OSError("Existem erros na analise dos arquivos.")

    referencias = {}
    plano = []

    for item in resultados:

        origem = PASTA_TESTE / item["nome"]
        hash_arquivo = item["hash"]

        if item["status"] == "UNICO":

            referencias[hash_arquivo] = origem

        else:

            destino = QUARENTENA / item["nome"]

            plano.append((
                origem,
                destino,
                referencias[hash_arquivo],
                hash_arquivo
            ))

    return plano


def executar_quarentena(plano):

    movidos = 0
    falhas = []

    for origem, destino, referencia, hash_arquivo in plano:

        try:

            if origem.is_symlink() or referencia.is_symlink():
                raise OSError("Link ignorado.")

            if (
                calcular_hash(origem) != hash_arquivo
                or calcular_hash(referencia) != hash_arquivo
            ):
                raise OSError("Conteudo alterado.")

            mover_com_historico(
                origem,
                destino,
                "QUARENTENA",
                hash_arquivo
            )

            movidos += 1

        except OSError as erro:
            falhas.append(str(erro))

    return movidos, falhas


if __name__ == "__main__":

    plano = planejar_quarentena()

    for origem, destino, referencia, hash_arquivo in plano:
        print(f"Duplicado: {origem.name}")

    print(f"Arquivos selecionados: {len(plano)}")