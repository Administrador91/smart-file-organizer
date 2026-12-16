from pathlib import Path
from datetime import datetime
from movimentacao import mover_duplicados
import hashlib
import csv

BASE = Path(__file__).resolve().parent
pasta = BASE / "arquivos_teste"
pasta_relatorios = BASE / "relatorios"

CATEGORIAS = {
    "Documentos": [".pdf", ".doc", ".docx", ".txt", ".rtf"],
    "Planilhas": [".xlsx", ".xls", ".csv", ".ods"],
    "Imagens": [".jpg", ".jpeg", ".png", ".gif", ".webp"],
    "Videos": [".mp4", ".avi", ".mkv", ".mov"],
    "Audios": [".mp3", ".wav", ".aac", ".flac"],
    "Apresentacoes": [".ppt", ".pptx"],
    "Compactados": [".zip", ".rar", ".7z"],
    "Programacao": [".py", ".js", ".html", ".css", ".php", ".sql"],
    "Executaveis": [".exe", ".msi"]
}


def classificar_arquivo(extensao):
    extensao = extensao.lower()

    for categoria, extensoes in CATEGORIAS.items():
        if extensao in extensoes:
            return categoria

    return "Outros"


def calcular_hash(arquivo):
    sha256 = hashlib.sha256()

    with open(arquivo, "rb") as conteudo:
        while True:
            bloco = conteudo.read(1024 * 1024)
            if not bloco:
                break
            sha256.update(bloco)

    return sha256.hexdigest()


def gerar_relatorio(dados):
    pasta_relatorios.mkdir(exist_ok=True)
    data = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    caminho = pasta_relatorios / f"analise_{data}.csv"

    with open(caminho, "x", newline="", encoding="utf-8-sig") as arquivo_csv:
        escritor = csv.writer(arquivo_csv, delimiter=";")
        escritor.writerow([
            "Arquivo", "Extensao", "Categoria", "Tamanho em bytes",
            "Hash SHA-256", "Status", "Destino sugerido"
        ])
        escritor.writerows(dados)

    print(f"\nRelatorio gerado: {caminho.name}")


def main():
    print("=" * 60)
    print("SMART FILE ORGANIZER - V1.5")
    print("MODO ANALISE E QUARENTENA")
    print("=" * 60)

    if not pasta.is_dir():
        print("Pasta nao encontrada.")
        return

    print("Pasta localizada com sucesso!")
    hashes = {}
    dados_relatorio = []
    total = 0
    tamanho_total = 0
    duplicados = 0
    espaco_recuperavel = 0
    erros = 0

    for arquivo in sorted(pasta.rglob("*")):
        if not arquivo.is_file() or arquivo.is_symlink():
            continue

        nome = str(arquivo.relative_to(pasta))
        extensao = arquivo.suffix
        categoria = classificar_arquivo(extensao)

        try:
            tamanho = arquivo.stat().st_size
            hash_arquivo = calcular_hash(arquivo)
        except OSError as erro:
            print(f"Erro ao analisar: {nome}")
            print(f"Motivo: {erro}")
            erros += 1
            continue

        if hash_arquivo in hashes:
            status = "DUPLICADO"
            destino = Path("quarentena") / nome
            duplicados += 1
            espaco_recuperavel += tamanho
        else:
            hashes[hash_arquivo] = nome
            status = "PRIMEIRA OCORRENCIA"
            destino = Path("organizados") / categoria / nome

        print(f"\nNome: {nome}")
        print(f"Extensao: {extensao}")
        print(f"Categoria: {categoria}")
        print(f"Tamanho: {tamanho} bytes")
        print(f"Hash: {hash_arquivo}")
        print(f"Status: {status}")
        print(f"Destino sugerido: {destino}")
        print("-" * 60)

        dados_relatorio.append([
            nome, extensao, categoria, tamanho,
            hash_arquivo, status, str(destino)
        ])

        total += 1
        tamanho_total += tamanho

    print("\nRESUMO DA ANALISE")
    print("=" * 60)
    print(f"Total de arquivos: {total}")
    print(f"Tamanho total: {tamanho_total} bytes")
    print(f"Arquivos duplicados: {duplicados}")
    print(f"Espaco recuperavel estimado: {espaco_recuperavel} bytes")
    print(f"Arquivos com erro: {erros}")

    try:
        gerar_relatorio(dados_relatorio)
        mover_duplicados(BASE, pasta, dados_relatorio, calcular_hash)
    except OSError as erro:
        print(f"Erro na operacao: {erro}")

    print("\nExecucao finalizada.")


if __name__ == "__main__":
    main()
