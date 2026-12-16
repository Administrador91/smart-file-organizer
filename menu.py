from main import main
from restauracao import restaurar_arquivos
from organizacao import organizar_arquivos
from desfazer import desfazer_organizacao
from historico import consultar_historico


def menu():

    while True:

        print("\n" + "=" * 50)
        print("SMART FILE ORGANIZER - V1.9")
        print("=" * 50)

        print("1 - Analisar arquivos e duplicados")
        print("2 - Restaurar arquivos da quarentena")
        print("3 - Organizar arquivos por categoria")
        print("4 - Desfazer organizacao")
        print("5 - Consultar historico de movimentacoes")
        print("0 - Sair")

        opcao = input("\nEscolha uma opcao: ").strip()

        if opcao == "1":
            main()

        elif opcao == "2":
            restaurar_arquivos()

        elif opcao == "3":
            organizar_arquivos()

        elif opcao == "4":
            desfazer_organizacao()

        elif opcao == "5":
            consultar_historico()

        elif opcao == "0":
            print("Sistema encerrado.")
            break

        else:
            print("Opcao invalida.")

        input("\nPressione ENTER para voltar ao menu...")


if __name__ == "__main__":
    try:
        menu()
    except KeyboardInterrupt:
        print("\nSistema interrompido pelo usuario.")