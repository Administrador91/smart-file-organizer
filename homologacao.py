"""V2.9 - homologacao isolada de quarentena e restauracao.

Este programa so movimenta arquivos ficticios criados por ele mesmo, em
uma sessao nova dentro da pasta do projeto. Nao aceita pastas reais.
"""

import argparse
import hashlib
import os
import re
import sqlite3
import stat
import uuid
from contextlib import closing
from pathlib import Path

from leitura_segura import ItemIgnorado, consultar_item, hash_seguro, validar_pasta

BASE = Path(os.path.abspath(__file__)).parent
PREFIXO = "homologacao_sfo_"
MARCADOR = "sessao_homologacao.txt"
NOME_BANCO = "historico_homologacao.db"

# Conteudo artificial, sem dados pessoais.
AMOSTRAS = {
    "referencia_A.txt": b"SFO - arquivo ficticio A - homologacao\n",
    "copia_A.txt": b"SFO - arquivo ficticio A - homologacao\n",
    "referencia_B.txt": b"SFO - arquivo ficticio B - homologacao\n",
    "copia_B.txt": b"SFO - arquivo ficticio B - homologacao\n",
    "unico.txt": b"SFO - arquivo ficticio unico\n",
}
COPIAS = {
    "copia_A.txt": "referencia_A.txt",
    "copia_B.txt": "referencia_B.txt",
}
HASHES = {
    nome: hashlib.sha256(conteudo).hexdigest()
    for nome, conteudo in AMOSTRAS.items()
}
OPERACOES = {"QUARENTENA", "RESTAURACAO"}


def escrever_novo(caminho, conteudo):
    # Modo exclusivo: nunca substitui um arquivo existente.
    with caminho.open("xb") as arquivo:
        arquivo.write(conteudo)
        arquivo.flush()
        os.fsync(arquivo.fileno())


def verificar_regular(caminho):
    info = consultar_item(caminho)
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"Nao e um arquivo regular: {caminho}")
    return info


def verificar_hash(caminho, esperado):
    info = verificar_regular(caminho)
    if hash_seguro(caminho, info) != esperado:
        raise OSError(f"Conteudo diferente do esperado: {caminho}")


def verificar_ausencia(caminho):
    # lstat detecta inclusive links com destino inexistente.
    try:
        caminho.lstat()
    except FileNotFoundError:
        return
    raise FileExistsError(f"Destino ja existe: {caminho}")


def conteudo_marcador(sessao):
    return f"SFO-HOMOLOGACAO-V1\n{sessao.name}\n".encode("ascii")


def validar_sessao(sessao):
    if (
        sessao.parent != BASE
        or not re.fullmatch(r"homologacao_sfo_[0-9a-f]{32}", sessao.name)
    ):
        raise ValueError("Somente sessoes de homologacao deste projeto sao permitidas.")

    for pasta in (sessao, sessao / "origem", sessao / "quarentena"):
        validar_pasta(pasta)

    marcador = conteudo_marcador(sessao)
    verificar_hash(sessao / MARCADOR, hashlib.sha256(marcador).hexdigest())
    verificar_regular(sessao / NOME_BANCO)


def criar_sessao():
    validar_pasta(BASE)
    sessao = BASE / (PREFIXO + uuid.uuid4().hex)
    sessao.mkdir(exist_ok=False)
    (sessao / "origem").mkdir()
    (sessao / "quarentena").mkdir()
    escrever_novo(sessao / MARCADOR, conteudo_marcador(sessao))
    for nome, conteudo in AMOSTRAS.items():
        escrever_novo(sessao / "origem" / nome, conteudo)
    escrever_novo(sessao / NOME_BANCO, b"")
    validar_sessao(sessao)
    with closing(sqlite3.connect(sessao / NOME_BANCO)) as conexao:
        with conexao:
            conexao.execute("""
                CREATE TABLE movimentacoes (
                    id INTEGER PRIMARY KEY,
                    operacao TEXT NOT NULL,
                    arquivo TEXT NOT NULL,
                    origem TEXT NOT NULL,
                    destino TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detalhe TEXT NOT NULL DEFAULT '',
                    data_hora_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
    return sessao


def caminhos(sessao, operacao, nome):
    if nome not in COPIAS or operacao not in OPERACOES:
        raise ValueError("Operacao ou arquivo fora da lista de amostras.")
    origem = sessao / "origem" / nome
    quarentena = sessao / "quarentena" / nome
    if operacao == "QUARENTENA":
        return origem, quarentena
    return quarentena, origem


def registrar(conexao, sessao, operacao, nome, status, detalhe=""):
    origem, destino = caminhos(sessao, operacao, nome)
    with conexao:
        cursor = conexao.execute("""
            INSERT INTO movimentacoes
                (operacao, arquivo, origem, destino, sha256, status, detalhe)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (operacao, nome, str(origem), str(destino), HASHES[nome], status, detalhe))
        return cursor.lastrowid


def atualizar(conexao, id_registro, status, detalhe=""):
    with conexao:
        conexao.execute("""
            UPDATE movimentacoes SET status = ?, detalhe = ?
            WHERE id = ? AND status = 'PENDENTE'
        """, (status, detalhe, id_registro))


def estado_arquivo(caminho, esperado):
    try:
        verificar_hash(caminho, esperado)
        return "VALIDO"
    except FileNotFoundError:
        return "AUSENTE"
    except (OSError, ValueError):
        return "INDETERMINADO"
    except Exception:
        # Por exemplo, um item ignorado pela leitura segura.
        return "INDETERMINADO"


def reconciliar(conexao, sessao):
    """Reconhece estados inequivocos; nunca apaga nada na recuperacao."""
    validar_sessao(sessao)
    registros = conexao.execute("""
        SELECT id, operacao, arquivo, origem, destino, sha256
        FROM movimentacoes WHERE status = 'PENDENTE' ORDER BY id
    """).fetchall()

    for id_registro, operacao, nome, origem_db, destino_db, hash_db in registros:
        try:
            origem, destino = caminhos(sessao, operacao, nome)
            if (str(origem), str(destino), HASHES[nome]) != (origem_db, destino_db, hash_db):
                raise ValueError("Registro nao corresponde a amostra esperada.")

            estado_origem = estado_arquivo(origem, HASHES[nome])
            estado_destino = estado_arquivo(destino, HASHES[nome])
            if estado_origem == "AUSENTE" and estado_destino == "VALIDO":
                atualizar(conexao, id_registro, "CONCLUIDO", "Confirmado na reconciliacao.")
            elif estado_origem == "VALIDO" and estado_destino == "AUSENTE":
                atualizar(conexao, id_registro, "NAO_EXECUTADO", "Origem preservada.")
            else:
                atualizar(
                    conexao, id_registro, "REVISAO_NECESSARIA",
                    f"Origem: {estado_origem}; destino: {estado_destino}."
                )
        except (OSError, ValueError) as erro:
            atualizar(conexao, id_registro, "REVISAO_NECESSARIA", str(erro))


def ultimo_estado(conexao, nome):
    return conexao.execute("""
        SELECT operacao, status FROM movimentacoes
        WHERE arquivo = ?
          AND status IN ('CONCLUIDO', 'PENDENTE', 'REVISAO_NECESSARIA')
        ORDER BY id DESC LIMIT 1
    """, (nome,)).fetchone()


def mover_sem_sobrescrever(origem, destino, esperado):
    """Apenas para amostras isoladas, na mesma unidade."""
    verificar_hash(origem, esperado)
    verificar_ausencia(destino)
    if os.name == "nt":
        # No Windows, rename falha quando o destino ja existe.
        os.rename(origem, destino)
    else:
        # Permite testar em Linux sem usar rename que sobrescreve.
        # Se houver interrupcao entre link e unlink, a reconciliacao
        # marca estado ambiguo e preserva os dois caminhos.
        os.link(origem, destino, follow_symlinks=False)
        verificar_hash(origem, esperado)
        verificar_hash(destino, esperado)
        if not os.path.samestat(origem.lstat(), destino.lstat()):
            raise OSError("Identidade dos arquivos mudou.")
        origem.unlink()

    verificar_hash(destino, esperado)
    verificar_ausencia(origem)


def executar(conexao, sessao, operacao, nome):
    origem, destino = caminhos(sessao, operacao, nome)
    try:
        validar_sessao(sessao)
        anterior = ultimo_estado(conexao, nome)
        if anterior and anterior[1] in {"PENDENTE", "REVISAO_NECESSARIA"}:
            raise OSError("Registro pendente ou ambiguo. Revisao manual necessaria.")
        if operacao == "RESTAURACAO" and anterior != ("QUARENTENA", "CONCLUIDO"):
            raise OSError("Nao ha quarentena concluida para esta copia.")
        if operacao == "QUARENTENA":
            if anterior == ("QUARENTENA", "CONCLUIDO"):
                raise OSError("Copia ja consta na quarentena.")
            # A referencia permanece intacta e precisa ter o mesmo SHA-256.
            referencia = sessao / "origem" / COPIAS[nome]
            verificar_hash(referencia, HASHES[nome])

        verificar_hash(origem, HASHES[nome])
        verificar_ausencia(destino)
    except (OSError, ValueError, ItemIgnorado) as erro:
        registrar(conexao, sessao, operacao, nome, "BLOQUEADO", str(erro))
        raise

    id_registro = registrar(conexao, sessao, operacao, nome, "PENDENTE")
    try:
        validar_sessao(sessao)
        if operacao == "QUARENTENA":
            verificar_hash(sessao / "origem" / COPIAS[nome], HASHES[nome])
        mover_sem_sobrescrever(origem, destino, HASHES[nome])
        atualizar(conexao, id_registro, "CONCLUIDO")
    except Exception:
        # Se o movimento falhar ou a atualizacao falhar, nao tentar
        # desfazer cegamente. Preservar o registro pendente/ambiguo.
        reconciliar(conexao, sessao)
        raise


def mostrar_estado(sessao, conexao):
    print("\n=== HISTORICO DA HOMOLOGACAO ===")
    for operacao, nome, status in conexao.execute("""
        SELECT operacao, arquivo, status FROM movimentacoes ORDER BY id
    """):
        print(f"{operacao} | {nome} | {status}")
    print("\nEstado dos arquivos ficticios:")
    for nome in AMOSTRAS:
        origem = estado_arquivo(sessao / "origem" / nome, HASHES[nome])
        quarentena = estado_arquivo(sessao / "quarentena" / nome, HASHES[nome])
        print(f"{nome}: origem={origem} | quarentena={quarentena}")
    print(f"Banco SQLite: {sessao / NOME_BANCO}")


def confirmar(pergunta):
    return input(f"{pergunta} (S/N): ").strip().casefold() == "s"


def executar_lote(conexao, sessao, operacao, nomes):
    erros = 0
    concluidos = 0
    for nome in nomes:
        try:
            executar(conexao, sessao, operacao, nome)
            concluidos += 1
            print(f"CONCLUIDO: {operacao} | {nome}")
        except Exception as erro:
            erros += 1
            print(f"ATENCAO: {nome}: {erro}")
    print(f"Concluidos: {concluidos} | Falhas: {erros}")


def main():
    parser = argparse.ArgumentParser(description="Homologacao isolada - Smart File Organizer")
    parser.add_argument(
        "--retomar", metavar="NOME_DA_SESSAO",
        help="Retoma uma sessao de homologacao existente somente para reconciliar/restaurar."
    )
    args = parser.parse_args()

    print("SMART FILE ORGANIZER - V2.9 - HOMOLOGACAO")
    print("Somente amostras ficticias. Nenhuma pasta real sera selecionada.")
    if args.retomar:
        if not re.fullmatch(r"homologacao_sfo_[0-9a-f]{32}", args.retomar):
            raise ValueError("Informe somente o nome de uma sessao de homologacao.")
        sessao = BASE / args.retomar
    else:
        sessao = criar_sessao()

    validar_sessao(sessao)
    print(f"\nSessao: {sessao}")
    print(f"Para retomar: python homologacao.py --retomar {sessao.name}")

    with closing(sqlite3.connect(sessao / NOME_BANCO)) as conexao:
        reconciliar(conexao, sessao)
        if not args.retomar:
            print("\nPREVIA DE QUARENTENA")
            for copia, referencia in COPIAS.items():
                print(f"{copia} -> quarentena | Preservar: {referencia}")
            if confirmar("Mover as duas copias FICTICIAS para a quarentena?"):
                executar_lote(conexao, sessao, "QUARENTENA", COPIAS)
            else:
                print("Quarentena cancelada.")
        reconciliar(conexao, sessao)
        restauraveis = [
            nome for nome in COPIAS
            if ultimo_estado(conexao, nome) == ("QUARENTENA", "CONCLUIDO")
        ]
        if restauraveis and confirmar(f"Restaurar {len(restauraveis)} copias FICTICIAS?"):
            executar_lote(conexao, sessao, "RESTAURACAO", restauraveis)
        mostrar_estado(sessao, conexao)
    print("\nHomologacao encerrada. Nenhuma pasta real foi movimentada.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nTeste interrompido. Nenhum descarte automatico sera realizado.")
    except Exception as erro:
        print(f"Homologacao interrompida: {erro}")
