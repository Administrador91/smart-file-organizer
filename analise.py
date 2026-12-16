from pathlib import Path
from main import calcular_hash, classificar_arquivo


def analisar_pasta(pasta):

    resultados = []
    hashes = {}
    erros = 0

    for arquivo in sorted(pasta.rglob("*")):

        if arquivo.is_file() and not arquivo.is_symlink():

            try:

                tamanho = arquivo.stat().st_size
                hash_arquivo = calcular_hash(arquivo)
                categoria = classificar_arquivo(arquivo.suffix)

                if hash_arquivo in hashes:
                    status = "DUPLICADO"

                else:
                    status = "UNICO"
                    hashes[hash_arquivo] = arquivo

                resultados.append({
                    "nome": str(arquivo.relative_to(pasta)),
                    "categoria": categoria,
                    "tamanho": tamanho,
                    "hash": hash_arquivo,
                    "status": status
                })

            except OSError:
                erros += 1

    return resultados, erros


if __name__ == "__main__":

    pasta = Path(__file__).resolve().parent / "arquivos_teste"

    resultados, erros = analisar_pasta(pasta)

    for item in resultados:
        print(item["nome"], "-", item["status"])

    print(f"Total analisado: {len(resultados)}")
    print(f"Erros: {erros}")