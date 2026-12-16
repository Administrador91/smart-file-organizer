import sqlite3
from banco import registrar_movimentacao, atualizar_status


def mover_com_historico(origem, destino, operacao, hash_arquivo):

    if not origem.is_file() or origem.is_symlink():
        raise OSError("Arquivo de origem invalido.")

    if destino.exists() or destino.is_symlink():
        raise FileExistsError("O destino ja existe.")

    try:

        id_registro = registrar_movimentacao(
            operacao,
            origem,
            destino,
            hash_arquivo,
            "PENDENTE"
        )

    except sqlite3.Error as erro:
        raise OSError(f"Falha ao registrar operacao: {erro}")

    try:

        destino.parent.mkdir(parents=True, exist_ok=True)

        origem.rename(destino)

    except OSError:

        try:
            atualizar_status(id_registro, "ERRO")

        except sqlite3.Error:
            print("Nao foi possivel atualizar o historico.")

        raise

    try:

        atualizar_status(id_registro, "CONCLUIDO")

    except sqlite3.Error:
        print(f"Atencao: confira o registro pendente {id_registro}.")


if __name__ == "__main__":
    print("Modulo de operacoes pronto!")