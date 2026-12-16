from pathlib import Path
from main import calcular_hash
from operacoes import mover_com_historico

BASE = Path(__file__).resolve().parent
organizados = BASE / "organizados"
pasta_original = BASE / "arquivos_teste"


def desfazer_organizacao():

    plano = []

    print("DESFAZER ORGANIZACAO")

    for arquivo in sorted(organizados.rglob("*")):

        if arquivo.is_file() and not arquivo.is_symlink():

            partes = arquivo.relative_to(organizados).parts

            if len(partes) < 2:
                continue

            nome = Path(*partes[1:])
            destino = pasta_original / nome

            plano.append((arquivo, destino))

            print(f"{arquivo.name} -> {destino.relative_to(BASE)}")

    if not plano:
        print("Nenhum arquivo para restaurar.")
        return

    resposta = input("\nDesfazer organizacao? (S/N): ").strip().upper()

    if resposta != "S":
        print("Operacao cancelada.")
        return

    restaurados = 0
    erros = 0

    for arquivo, destino in plano:

        try:

            hash_arquivo = calcular_hash(arquivo)

            mover_com_historico(
                arquivo,
                destino,
                "DESFAZER_ORGANIZACAO",
                hash_arquivo
            )

            print(f"Restaurado: {arquivo.name}")
            restaurados += 1

        except OSError as erro:

            print(f"Erro: {erro}")
            erros += 1

    print("\nRESUMO DA OPERACAO")
    print(f"Arquivos restaurados: {restaurados}")
    print(f"Erros: {erros}")


if __name__ == "__main__":
    desfazer_organizacao()