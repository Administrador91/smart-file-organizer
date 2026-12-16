"""Prepara uma demonstração em arquivos_teste, sem usar Downloads."""

from pathlib import Path

import banco
from leitura_segura import validar_pasta

BASE = Path(__file__).absolute().parent

AMOSTRAS = {
    "aula_python.txt": "Material fictício da aula de Python.\n",
    "aula_python_copia.txt": "Material fictício da aula de Python.\n",
    "anotacoes.txt": "Notas fictícias para a demonstração.\n",
    "relatorio.csv": "mes;total\nJaneiro;120\nFevereiro;180\n",
    "curriculo_exemplo.txt": "Currículo de exemplo. Nenhum dado pessoal.\n",
}


def preparar():
    validar_pasta(BASE)
    pasta = BASE / "arquivos_teste"
    # Não escrever em uma instalação que já possui dados de teste ou histórico.
    for caminho in (pasta, banco.BANCO, BASE / "organizados", BASE / "quarentena"):
        try:
            caminho.lstat()
        except FileNotFoundError:
            continue
        raise FileExistsError(f"Já existe: {caminho.name}. Use uma cópia nova do projeto.")

    pasta.mkdir(exist_ok=False)
    for nome, conteudo in AMOSTRAS.items():
        with (pasta / nome).open("x", encoding="utf-8") as arquivo:
            arquivo.write(conteudo)
    with banco.BANCO.open("xb"):
        pass
    banco.criar_banco()
    print(f"Pronto: {len(AMOSTRAS)} arquivos fictícios em {pasta}.")
    print("Abra python interface.py e escolha Analisar pasta → arquivos_teste.")


if __name__ == "__main__":
    try:
        preparar()
    except (OSError, ValueError) as erro:
        print(f"Demonstração não preparada: {erro}")
        raise SystemExit(1)
