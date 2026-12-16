from pathlib import Path
from main import calcular_hash
from operacoes import mover_com_historico

BASE = Path(__file__).resolve().parent
quarentena = BASE / "quarentena"
pasta_original = BASE / "arquivos_teste"


def restaurar_arquivos():

    arquivos = [
        arquivo for arquivo in sorted(quarentena.rglob("*"))
        if arquivo.is_file() and not arquivo.is_symlink()
    ]

    if not arquivos:
        print("Nenhum arquivo para restaurar.")
        return

    print("ARQUIVOS DISPONIVEIS PARA RESTAURACAO")

    for arquivo in arquivos:
        print(arquivo.relative_to(quarentena))

    resposta = input("\nRestaurar arquivos? (S/N): ").strip().upper()

    if resposta != "S":
        print("Restauracao cancelada.")
        return

    restaurados = 0
    erros = 0

    for arquivo in arquivos:

        nome = arquivo.relative_to(quarentena)
        destino = pasta_original / nome

        try:

            hash_arquivo = calcular_hash(arquivo)

            mover_com_historico(
                arquivo,
                destino,
                "RESTAURACAO",
                hash_arquivo
            )

            print(f"Restaurado: {nome}")
            restaurados += 1

        except OSError as erro:

            print(f"Erro: {erro}")
            erros += 1

    print("\nRESUMO DA RESTAURACAO")
    print(f"Arquivos restaurados: {restaurados}")
    print(f"Erros: {erros}")


if __name__ == "__main__":
    restaurar_arquivos()