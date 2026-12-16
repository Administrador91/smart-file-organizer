from pathlib import Path
from main import classificar_arquivo, calcular_hash
from operacoes import mover_com_historico

BASE = Path(__file__).resolve().parent
pasta = BASE / "arquivos_teste"
organizados = BASE / "organizados"


def organizar_arquivos():

    plano = []
    hashes = set()

    print("ORGANIZACAO AUTOMATICA")

    for arquivo in sorted(pasta.rglob("*")):

        if arquivo.is_file() and not arquivo.is_symlink():

            nome = arquivo.relative_to(pasta)
            categoria = classificar_arquivo(arquivo.suffix)
            destino = organizados / categoria / nome

            try:
                hash_arquivo = calcular_hash(arquivo)

            except OSError as erro:
                print(f"Erro na analise: {erro}")
                return

            if hash_arquivo in hashes:
                print("Existem duplicados. Execute a analise primeiro.")
                return

            hashes.add(hash_arquivo)

            plano.append((arquivo, destino, hash_arquivo))

            print(f"\nArquivo: {nome}")
            print(f"Categoria: {categoria}")
            print(f"Destino: {destino.relative_to(BASE)}")

    if not plano:
        print("Nenhum arquivo para organizar.")
        return

    resposta = input("\nOrganizar arquivos? (S/N): ").strip().upper()

    if resposta != "S":
        print("Organizacao cancelada.")
        return

    movidos = 0
    erros = 0

    for arquivo, destino, hash_original in plano:

        try:

            if calcular_hash(arquivo) != hash_original:
                raise OSError("Conteudo do arquivo alterado.")

            mover_com_historico(
                arquivo,
                destino,
                "ORGANIZACAO",
                hash_original
            )

            print(f"Organizado: {arquivo.name}")
            movidos += 1

        except OSError as erro:

            print(f"Erro: {erro}")
            erros += 1

    print("\nRESUMO DA ORGANIZACAO")
    print(f"Arquivos organizados: {movidos}")
    print(f"Erros: {erros}")


if __name__ == "__main__":
    organizar_arquivos()