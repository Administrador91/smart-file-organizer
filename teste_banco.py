import sqlite3
import banco

from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing

with TemporaryDirectory() as pasta:

    banco.BANCO = Path(pasta) / "teste.db"

    id_registro = banco.registrar_movimentacao(
        "TESTE",
        "origem.txt",
        "destino.txt",
        None,
        "PENDENTE"
    )

    with closing(sqlite3.connect(banco.BANCO)) as conexao:

        status_anterior = conexao.execute("""
            SELECT status
            FROM movimentacoes
            WHERE id = ?
        """, (id_registro,)).fetchone()[0]

        print(f"Status anterior: {status_anterior}")

        banco.atualizar_status(id_registro, "CONCLUIDO")

        status_atual = conexao.execute("""
            SELECT status
            FROM movimentacoes
            WHERE id = ?
        """, (id_registro,)).fetchone()[0]

        print(f"Status atual: {status_atual}")