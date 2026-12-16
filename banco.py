import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent
BANCO = BASE / "historico.db"


def criar_banco():

    conexao = sqlite3.connect(BANCO)

    try:
        conexao.execute("""
            CREATE TABLE IF NOT EXISTS movimentacoes (
                id INTEGER PRIMARY KEY,
                operacao TEXT NOT NULL,
                origem TEXT NOT NULL,
                destino TEXT NOT NULL,
                hash_arquivo TEXT,
                status TEXT NOT NULL,
                data_hora TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conexao.commit()

    finally:
        conexao.close()


def registrar_movimentacao(operacao, origem, destino, hash_arquivo, status):

    criar_banco()

    conexao = sqlite3.connect(BANCO)

    try:
        cursor = conexao.execute("""
            INSERT INTO movimentacoes (
                operacao,
                origem,
                destino,
                hash_arquivo,
                status
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            operacao,
            str(origem),
            str(destino),
            hash_arquivo,
            status
        ))

        conexao.commit()

        return cursor.lastrowid

    finally:
        conexao.close()


def atualizar_status(id_registro, status):

    conexao = sqlite3.connect(BANCO)

    try:
        conexao.execute("""
            UPDATE movimentacoes
            SET status = ?
            WHERE id = ?
        """, (status, id_registro))

        conexao.commit()

    finally:
        conexao.close()


if __name__ == "__main__":
    criar_banco()
    print("Banco de dados pronto para receber movimentacoes!")