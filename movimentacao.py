from operacoes import mover_com_historico


def mover_duplicados(base, pasta, dados, calcular_hash):

    duplicados = [
        item for item in dados
        if item[5] == "DUPLICADO"
    ]

    if not duplicados:
        print("\nNenhum arquivo duplicado encontrado.")
        return

    print("\nQUARENTENA DE ARQUIVOS")
    print(f"Arquivos selecionados: {len(duplicados)}")

    for item in duplicados:
        print(f" - {item[0]}")

    resposta = input(
        "\nMover duplicados para quarentena? (S/N): "
    ).strip().upper()

    if resposta != "S":
        print("Movimentacao cancelada pelo usuario.")
        return

    movidos = 0
    erros = 0

    referencias = {
        item[4]: pasta / item[0]
        for item in dados
        if item[5] == "PRIMEIRA OCORRENCIA"
    }

    for item in duplicados:

        nome = item[0]
        hash_original = item[4]

        origem = pasta / nome
        destino = base / "quarentena" / nome

        try:

            referencia = referencias[hash_original]

            if origem.is_symlink() or referencia.is_symlink():
                raise OSError("Link ignorado.")

            if (
                calcular_hash(origem) != hash_original
                or calcular_hash(referencia) != hash_original
            ):
                raise OSError("Conteudo do arquivo alterado.")

            mover_com_historico(
                origem,
                destino,
                "QUARENTENA",
                hash_original
            )

            print(f"Movido: {nome}")
            movidos += 1

        except OSError as erro:
            print(f"Erro ao mover {nome}: {erro}")
            erros += 1

    print("\nRESUMO DA MOVIMENTACAO")
    print(f"Arquivos movidos: {movidos}")
    print(f"Erros: {erros}")
    print("Nenhum arquivo foi excluido permanentemente.")