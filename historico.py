import sqlite3
from banco import BANCO, criar_banco


def consultar_historico():

    criar_banco()

    conexao = sqlite3.connect(BANCO)

    try:

        registros = conexao.execute("""
            SELECT id, operacao, origem, destino,
                   status, data_hora
            FROM movimentacoes
            ORDER BY id DESC
        """).fetchall()

        resumo = conexao.execute("""
            SELECT
                operacao,
                status,
                COUNT(*) AS quantidade
            FROM movimentacoes
            GROUP BY operacao, status
            ORDER BY operacao
        """).fetchall()

    finally:
        conexao.close()

    print("=" * 50)
    print("HISTORICO DE MOVIMENTACOES")
    print("=" * 50)

    for registro in registros:

        print(f"ID: {registro[0]}")
        print(f"Operacao: {registro[1]}")
        print(f"Origem: {registro[2]}")
        print(f"Destino: {registro[3]}")
        print(f"Status: {registro[4]}")
        print(f"Data e hora UTC: {registro[5]}")
        print("-" * 50)

    print("\nRESUMO GERENCIAL")
    print("=" * 50)

    for operacao, status, quantidade in resumo:

        print(f"{operacao} | {status} | {quantidade}")

    print(f"\nTotal de registros: {len(registros)}")


if __name__ == "__main__":
    consultar_historico()