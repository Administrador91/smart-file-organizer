# Entrada simples por padrao. O painel original permanece acessivel.
if __name__ == "__main__":
    import sys
    if "--avancado" not in sys.argv:
        from painel_simples import iniciar_painel
        if not iniciar_painel():
            raise SystemExit(0)

import csv
import sqlite3
import threading
from queue import Queue, Empty
import tkinter as tk
from contextlib import closing
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from banco import BANCO
from analise import analisar_pasta
from leitura_segura import analisar_somente_leitura
from acoes_gui import planejar_quarentena, executar_quarentena
from recuperacao import planejar_restauracao, executar_restauracao
from organizacao_gui import (
    planejar_organizacao,
    executar_organizacao,
    planejar_reversao,
    executar_reversao
)

PASTA_TESTE = Path(__file__).resolve().parent / "arquivos_teste"

janela = tk.Tk()
janela.title("Smart File Organizer - V3.2 (avancado)")
janela.geometry("1100x700")
janela.minsize(850, 580)
janela.configure(bg="#0f172a")

# A pasta de teste permanece fixa. A selecao externa nunca muda
# a origem das operacoes de movimentacao.
modo_externo = False
ocupado = False
pasta_externa = None
fila_resultados = Queue()
botoes_menu = []
botoes_movimentacao = []
arquivos_analisados = []
grupos_duplicatas = {}
itens_por_linha = {}
lista_ativa = False
resumo_analise = ""



def configurar_tabela(colunas):
    itens_por_linha.clear()
    itens = tabela.get_children()
    if itens:
        tabela.delete(*itens)

    tabela["columns"] = [coluna[0] for coluna in colunas]

    for nome, rotulo, largura in colunas:
        tabela.heading(nome, text=rotulo)
        tabela.column(nome, width=largura, anchor="w")


def atualizar_botoes():
    for botao in botoes_menu:
        botao.configure(state="disabled" if ocupado else "normal")

    if modo_externo:
        for botao in botoes_movimentacao:
            botao.configure(state="disabled")

    for controle in controles_filtro:
        controle.configure(
            state="normal" if lista_ativa and not ocupado else "disabled"
        )

    if not modo_externo:
        botao_simular.configure(state="disabled")

    botao_teste.configure(
        text="Voltar ao modo de teste" if modo_externo else "Analisar arquivos (teste)"
    )


def definir_modo(externo, pasta=None):
    global modo_externo, pasta_externa
    modo_externo = externo
    pasta_externa = pasta
    if externo:
        rotulo_modo.configure(text="Somente leitura", fg="#38bdf8")
        rotulo_pasta.configure(text=f"Pasta selecionada: {pasta}")
    else:
        rotulo_modo.configure(text="Modo de teste", fg="#94a3b8")
        rotulo_pasta.configure(text=f"Pasta de teste: {PASTA_TESTE}")
    atualizar_botoes()


def invalidar_analise_apos_movimentacao_real():
    if modo_externo:
        ocultar_lista()
        configurar_lista()
        titulo.config(text="Analise somente leitura")
        indicador.config(text="Analise desatualizada. Selecione a pasta novamente.")


def abrir_downloads_real():
    if ocupado:
        return
    try:
        from organizar_downloads import abrir_organizador_downloads
        abrir_organizador_downloads(
            janela, ao_mudar=invalidar_analise_apos_movimentacao_real
        )
    except ImportError as erro:
        messagebox.showerror("Organizar Downloads", str(erro), parent=janela)


def movimentacao_permitida():
    if ocupado or modo_externo:
        messagebox.showwarning(
            "Operacao bloqueada",
            "Movimentacoes disponiveis apenas no modo de teste.",
            parent=janela
        )
        return False
    return True


def formatar_tamanho(tamanho):
    """Unidades decimais: 1 KB = 1000 bytes."""
    valor = float(tamanho)
    if valor < 1000:
        return f"{int(valor)} B"
    for unidade in ("KB", "MB", "GB", "TB", "PB"):
        valor /= 1000
        if valor < 1000 or unidade == "PB":
            return f"{valor:.2f}".replace(".", ",") + f" {unidade}"


def ocultar_lista():
    global arquivos_analisados, lista_ativa, resumo_analise, grupos_duplicatas
    arquivos_analisados = []
    grupos_duplicatas = {}
    lista_ativa = False
    resumo_analise = ""
    busca_var.set("")
    duplicados_var.set(False)
    ferramentas.pack_forget()
    rotulo_exibicao.pack_forget()
    atualizar_botoes()


def configurar_lista():
    configurar_tabela([
        ("nome", "Arquivo", 320),
        ("categoria", "Categoria", 130),
        ("tamanho", "Tamanho", 100),
        ("status", "Status", 230)
    ])


def filtrar_arquivos(arquivos, busca, somente_duplicados):
    termo = busca.strip().casefold()
    return [
        item for item in arquivos
        if (not termo or termo in str(item["nome"]).casefold())
        and (not somente_duplicados or item["status"] == "DUPLICADO")
    ]


def chave_grupo(item):
    hash_arquivo = item.get("hash")
    if not hash_arquivo or item["status"] == "ERRO DE LEITURA":
        return None

    return item["tamanho"], hash_arquivo


def preparar_grupos(arquivos):
    # Copiamos os registros para nao modificar o retorno da analise.
    registros = [dict(item) for item in arquivos]
    grupos = {}
    for item in registros:
        chave = chave_grupo(item)
        if chave is not None:
            grupos.setdefault(chave, []).append(item)

    grupos_duplicados = {}
    for chave, itens in grupos.items():
        copias = [item for item in itens if item["status"] == "DUPLICADO"]
        referencias = [
            item for item in itens
            if item["status"] in ("UNICO", "SEM DUPLICATA DETECTADA", "REFERENCIA")
        ]
        if not copias or len(referencias) != 1:
            continue
        referencia = referencias[0]
        referencia["status"] = "REFERENCIA"
        grupos_duplicados[chave] = (referencia, [referencia] + copias)

    return registros, grupos_duplicados


def texto_detalhes(item, pasta, grupos):
    caminho = str(pasta / item["nome"])
    hash_arquivo = item.get("hash")
    chave = chave_grupo(item)
    linhas = [
        "CAMINHO COMPLETO",
        caminho,
        "",
        f"Categoria: {item['categoria']}",
        f"Tamanho: {formatar_tamanho(item['tamanho'])} ({item['tamanho']} bytes)",
        f"Status: {item['status']}",
        "",
        "SHA-256",
        str(hash_arquivo) if hash_arquivo else "Nao calculado ou indisponivel nesta analise.",
        ""
    ]
    grupo = grupos.get(chave)
    if grupo:
        referencia, itens = grupo
        linhas += [
            "REFERENCIA DO GRUPO",
            str(pasta / referencia["nome"]),
            "",
            f"ARQUIVOS COM O MESMO CONTEUDO ({len(itens)})",
        ]
        for membro in itens:
            papel = "Referencia" if membro is referencia else "Copia"
            if membro is item:
                papel += " - selecionado"
            linhas += [f"[{papel}]", str(pasta / membro["nome"]), ""]
        linhas += [
            "A referencia foi escolhida durante a comparacao. "
            "Isso nao comprova qual arquivo foi criado primeiro."
        ]
    elif item["status"] == "DUPLICADO":
        linhas.append("Referencia indisponivel nesta analise. Nao presuma qual arquivo manter.")
    else:
        linhas.append("Nenhum grupo de duplicatas identificado para este arquivo.")

    linhas += [
        "",
        "Dados do momento da analise. Os arquivos podem ter mudado desde entao.",
        "Esta janela nao abre, move nem altera arquivos."
    ]
    return "\n".join(linhas)


def mostrar_janela_texto(titulo_janela, texto, caminho_copiar=None):
    detalhe = tk.Toplevel(janela)
    detalhe.title(titulo_janela)
    detalhe.geometry("800x530")
    detalhe.minsize(500, 350)
    detalhe.configure(bg="#0f172a")
    detalhe.transient(janela)

    # Reservar a barra inferior ANTES da area de texto expansivel.
    botoes = tk.Frame(detalhe, bg="#0f172a")
    botoes.pack(side="bottom", fill="x", padx=16, pady=(8, 16))
    ttk.Button(botoes, text="Fechar", command=detalhe.destroy).pack(side="right")

    if caminho_copiar is not None:
        def copiar_caminho():
            detalhe.clipboard_clear()
            detalhe.clipboard_append(caminho_copiar)
            botao_copiar.config(text="Caminho copiado")

        botao_copiar = ttk.Button(
            botoes, text="Copiar caminho", command=copiar_caminho
        )
        botao_copiar.pack(side="left")

    quadro = tk.Frame(detalhe, bg="#0f172a")
    quadro.pack(fill="both", expand=True, padx=16, pady=(16, 0))
    area = tk.Text(
        quadro, wrap="word", bg="#1e293b", fg="#f1f5f9",
        font=("Segoe UI", 11), padx=10, pady=10, width=40, height=10
    )
    barra = ttk.Scrollbar(quadro, orient="vertical", command=area.yview)
    area.configure(yscrollcommand=barra.set)
    barra.pack(side="right", fill="y")
    area.pack(side="left", fill="both", expand=True)
    area.insert("1.0", texto)
    area.configure(state="disabled")
    detalhe.bind("<Escape>", lambda evento: detalhe.destroy())
    detalhe.grab_set()
    area.focus_set()


def abrir_detalhes(evento=None):
    if ocupado or not lista_ativa:
        return
    if evento is not None:
        linha = tabela.identify_row(evento.y)
    else:
        selecao = tabela.selection()
        if len(selecao) > 1:
            messagebox.showinfo(
                "Detalhes", "Selecione apenas um arquivo para ver os detalhes.",
                parent=janela
            )
            return
        linha = selecao[0] if selecao else None
    item = itens_por_linha.get(linha)
    if item is None:
        if evento is None:
            messagebox.showinfo(
                "Detalhes", "Selecione uma linha da lista de arquivos.",
                parent=janela
            )
        return

    pasta = pasta_externa if modo_externo else PASTA_TESTE
    if pasta is None:
        return

    mostrar_janela_texto(
        "Detalhes do arquivo",
        texto_detalhes(item, pasta, grupos_duplicatas),
        str(pasta / item["nome"])
    )


def celula_csv_segura(valor):
    texto = str(valor)
    # Evita que nomes de arquivos sejam interpretados como formulas no Excel.
    aparado = texto.lstrip()
    if texto.startswith(("\t", "\r", "\n")) or aparado.startswith(("=", "+", "-", "@")):
        return "'" + texto
    return texto


def gravar_relatorio_csv(caminho, pasta, arquivos, grupos):
    """Cria apenas um novo CSV; nunca substitui um arquivo existente."""
    with Path(caminho).open("x", encoding="utf-8-sig", newline="") as arquivo_csv:
        escritor = csv.writer(arquivo_csv, delimiter=";")
        escritor.writerow([
            "Arquivo relativo", "Caminho completo", "Categoria", "Tamanho (bytes)",
            "Status", "Referencia (caminho completo)", "SHA-256"
        ])
        for item in arquivos:
            grupo = grupos.get(chave_grupo(item))
            referencia = str(pasta / grupo[0]["nome"]) if grupo else ""
            escritor.writerow([
                celula_csv_segura(item["nome"]),
                celula_csv_segura(pasta / item["nome"]),
                celula_csv_segura(item["categoria"]),
                item["tamanho"],
                celula_csv_segura(item["status"]),
                celula_csv_segura(referencia),
                celula_csv_segura(item.get("hash") or "")
            ])


def exportar_csv():
    if ocupado or not lista_ativa:
        return
    pasta = pasta_externa if modo_externo else PASTA_TESTE
    if pasta is None:
        return
    # Exporta a analise completa, mesmo que a tabela esteja filtrada.
    if not messagebox.askyesno(
        "Exportar relatorio",
        f"Exportar todos os {len(arquivos_analisados)} arquivos analisados?\n\n"
        "O CSV contera nomes, caminhos completos, tamanhos, status e hashes "
        "disponiveis. Nenhum arquivo existente sera alterado.",
        parent=janela
    ):
        return

    caminho = filedialog.asksaveasfilename(
        parent=janela,
        title="Salvar relatorio completo",
        initialfile="analise_arquivos.csv",
        defaultextension=".csv",
        filetypes=[("Arquivo CSV", "*.csv")]
    )
    if not caminho:
        return

    if Path(caminho).suffix.lower() != ".csv":
        messagebox.showwarning("Exportacao", "Escolha um nome terminado em .csv.", parent=janela)
        return
    try:
        gravar_relatorio_csv(caminho, pasta, arquivos_analisados, grupos_duplicatas)
    except FileExistsError:
        messagebox.showwarning(
            "Exportacao", "O arquivo ja existe. Escolha outro nome; nada foi substituido.",
            parent=janela
        )
        return
    except (OSError, UnicodeError, csv.Error) as erro:
        messagebox.showerror(
            "Exportacao interrompida",
            f"{erro}\n\nSe um novo CSV foi criado, ele pode estar incompleto.",
            parent=janela
        )
        return

    messagebox.showinfo(
        "Exportacao concluida",
        f"Registros exportados: {len(arquivos_analisados)}\n\n{caminho}",
        parent=janela
    )


def texto_simulacao(selecionados, pasta, grupos):
    if not selecionados:
        raise ValueError("Marque Somente duplicados e selecione uma ou mais linhas da tabela.")

    # Todas as linhas da selecao precisam ser copias com referencia conhecida.
    # Nao existe chamada a operacoes de movimentacao nesta funcao.
    plano = []
    for item in selecionados:
        grupo = grupos.get(chave_grupo(item))
        if (
            item["status"] != "DUPLICADO"
            or grupo is None
            or not any(membro is item for membro in grupo[1][1:])
        ):
            raise ValueError(
                "Selecione apenas copias DUPLICADO com referencia conhecida. "
                "Arquivos de referencia e arquivos unicos nao entram na simulacao."
            )
        plano.append((item, grupo[0]))

    tamanho = sum(item["tamanho"] for item, _ in plano)
    linhas = [
        "SIMULACAO DE QUARENTENA - NENHUM ARQUIVO SERA MOVIDO",
        "",
        f"Copias selecionadas: {len(plano)}",
        f"Tamanho logico total: {formatar_tamanho(tamanho)} (estimativa)",
        "Destino da quarentena: ainda nao definido.",
        "",
        "Esta previa usa os resultados da analise anterior. "
        "Nao verifica novamente o conteudo e nao autoriza nenhuma movimentacao.",
        ""
    ]
    for numero, (item, referencia) in enumerate(plano, start=1):
        linhas += [
            f"COPIA {numero} - {formatar_tamanho(item['tamanho'])}",
            str(pasta / item["nome"]),
            "Referencia que seria preservada:",
            str(pasta / referencia["nome"]),
            ""
        ]

    linhas.append("Somente leitura. Nenhum arquivo foi movimentado ou excluido.")
    return "\n".join(linhas)


def simular_selecao():
    if ocupado or not lista_ativa or not modo_externo or pasta_externa is None:
        return
    selecionados = [
        itens_por_linha[linha] for linha in tabela.selection()
        if linha in itens_por_linha
    ]
    try:
        texto = texto_simulacao(selecionados, pasta_externa, grupos_duplicatas)
    except ValueError as erro:
        messagebox.showwarning("Simulacao", str(erro), parent=janela)
        return
    mostrar_janela_texto("Simulacao - somente leitura", texto)


def atualizar_selecao(evento=None):
    if ocupado or not lista_ativa:
        return
    quantidade = sum(linha in itens_por_linha for linha in tabela.selection())
    rotulo_exibicao.config(
        text=f"Exibindo {len(itens_por_linha)} de {len(arquivos_analisados)} arquivos"
             f" | Selecionados: {quantidade}"
    )


def mostrar_lista(arquivos, resumo, ao_terminar=None):
    global arquivos_analisados, lista_ativa, resumo_analise, grupos_duplicatas
    arquivos_analisados, grupos_duplicatas = preparar_grupos(arquivos)
    lista_ativa = True
    duplicados = [item for item in arquivos if item["status"] == "DUPLICADO"]
    tamanho_copias = sum(item["tamanho"] for item in duplicados)
    # Tamanho logico das copias sinalizadas, nao espaco fisico garantido.
    resumo_analise = (
        f"{resumo}\nTamanho das copias duplicadas: "
        f"{formatar_tamanho(tamanho_copias)} (estimativa)"
    )
    indicador.config(text=resumo_analise)
    busca_var.set("")
    duplicados_var.set(False)
    ferramentas.pack(fill="x", pady=(0, 5), before=quadro_tabela)
    rotulo_exibicao.pack(fill="x", pady=(0, 8), before=quadro_tabela)
    renderizar_lista(ao_terminar)


def aplicar_filtro(evento=None):
    if ocupado or not lista_ativa:
        return
    renderizar_lista()


def limpar_filtro():
    if ocupado or not lista_ativa:
        return
    busca_var.set("")
    duplicados_var.set(False)
    aplicar_filtro()


def renderizar_lista(ao_terminar=None):
    global ocupado
    ocupado = True
    atualizar_botoes()

    itens = filtrar_arquivos(
        arquivos_analisados, busca_var.get(), duplicados_var.get()
    )
    configurar_lista()
    rotulo_exibicao.config(text=f"Exibindo {len(itens)} de {len(arquivos_analisados)} arquivos")

    # Inserir em lotes para nao travar a interface em listas maiores.
    def inserir_lote(inicio=0):
        fim = min(inicio + 250, len(itens))
        for item in itens[inicio:fim]:
            status = item["status"]
            tag = (
                "duplicado" if status == "DUPLICADO"
                else "erro" if status == "ERRO DE LEITURA"
                else "referencia" if status == "REFERENCIA"
                else "normal"
            )
            linha = tabela.insert("", "end", values=(
                item["nome"], item["categoria"],
                formatar_tamanho(item["tamanho"]), status
            ), tags=(tag,))
            itens_por_linha[linha] = item
        if fim < len(itens):
            janela.after(1, inserir_lote, fim)
            return
        finalizar_analise_externa()
        if ao_terminar is not None:
            ao_terminar()

    inserir_lote()


def selecionar_pasta():
    global ocupado
    if ocupado:
        return

    selecionada = filedialog.askdirectory(
        title="Selecione uma pasta para analisar (somente leitura)",
        parent=janela,
        mustexist=True
    )
    if not selecionada:
        return

    pasta = Path(selecionada).absolute()
    ocupado = True
    definir_modo(True, pasta)
    ocultar_lista()
    configurar_lista()
    titulo.config(text="Analise somente leitura")
    indicador.config(text="Analisando arquivos... aguarde.")
    progresso.pack(fill="x", pady=(0, 12), before=quadro_tabela)
    progresso.start(12)

    # Somente a thread principal atualiza a interface Tkinter.
    def trabalhar():
        try:
            resultado = analisar_somente_leitura(pasta)
            fila_resultados.put(("ok", resultado))
        except Exception as erro:
            fila_resultados.put(("erro", str(erro)))

    try:
        threading.Thread(target=trabalhar, daemon=True).start()
    except RuntimeError as erro:
        concluir_analise_externa("erro", str(erro))
        return
    janela.after(100, verificar_resultado)


def verificar_resultado():
    try:
        tipo, resultado = fila_resultados.get_nowait()
    except Empty:
        janela.after(100, verificar_resultado)
        return

    concluir_analise_externa(tipo, resultado)


def finalizar_analise_externa():
    global ocupado
    progresso.stop()
    progresso.pack_forget()
    ocupado = False
    atualizar_botoes()
    atualizar_selecao()


def concluir_analise_externa(tipo, resultado):
    if tipo == "erro":
        indicador.config(text="Analise interrompida. Nenhuma movimentacao realizada.")
        finalizar_analise_externa()
        messagebox.showerror("Analise somente leitura", resultado, parent=janela)
        return

    arquivos = resultado["arquivos"]
    erros = resultado["erros"]
    resumo = (
        f"Arquivos: {len(arquivos)} | "
        f"Duplicados: {resultado['duplicados']} | "
        f"Ignorados: {resultado['ignorados']} | Erros: {len(erros)}"
    )

    def avisar_erros():
        if erros:
            messagebox.showwarning(
                "Analise parcial",
                f"{len(erros)} erros durante a leitura.\n\n"
                + "\n".join(erros[:5]),
                parent=janela
            )

    mostrar_lista(arquivos, resumo, avisar_erros)


def exibir_analise():
    if ocupado:
        return
    definir_modo(False)
    ocultar_lista()
    configurar_lista()
    titulo.config(text="Analise de arquivos (teste)")
    indicador.config(text="")
    try:
        if not PASTA_TESTE.is_dir():
            raise OSError("Pasta de testes nao encontrada.")

        resultados, erros = analisar_pasta(PASTA_TESTE)
        duplicados = sum(
            item["status"] == "DUPLICADO"
            for item in resultados
        )
        resumo = (
            f"Arquivos: {len(resultados)} | "
            f"Duplicados: {duplicados} | Erros: {erros}"
        )
        mostrar_lista(resultados, resumo)

    except OSError as erro:
        messagebox.showerror("Erro", str(erro), parent=janela)


def exibir_historico():
    if ocupado:
        return
    try:
        with closing(sqlite3.connect(BANCO)) as conexao:
            registros = conexao.execute("""
                SELECT operacao, status, COUNT(*)
                FROM movimentacoes
                GROUP BY operacao, status
                ORDER BY operacao
            """).fetchall()

        ocultar_lista()
        configurar_tabela([
            ("operacao", "Operacao", 250),
            ("status", "Status", 150),
            ("quantidade", "Quantidade", 100)
        ])

        for registro in registros:
            tabela.insert("", "end", values=registro)

        total = sum(registro[2] for registro in registros)

        titulo.config(text="Historico de movimentacoes (teste)")
        indicador.config(text=f"Total de movimentacoes: {total}")

    except sqlite3.Error as erro:
        messagebox.showerror("Erro", str(erro), parent=janela)


def enviar_quarentena():
    if not movimentacao_permitida():
        return
    try:
        plano = planejar_quarentena()

        if not plano:
            messagebox.showinfo(
                "Quarentena",
                "Nenhum arquivo duplicado encontrado.",
                parent=janela
            )
            return

        arquivos = "\n".join(
            str(origem.relative_to(PASTA_TESTE))
            for origem, destino, referencia, hash_arquivo in plano
        )

        confirmar = messagebox.askyesno(
            "Confirmar movimentacao",
            f"Mover {len(plano)} arquivos para quarentena?\n\n"
            f"{arquivos}\n\n"
            "Nenhum arquivo sera excluido permanentemente.",
            parent=janela
        )

        if not confirmar:
            return

        movidos, falhas = executar_quarentena(plano)

        exibir_analise()

        mensagem = (
            f"Arquivos movidos: {movidos}\n"
            f"Erros: {len(falhas)}"
        )

        if falhas:
            mensagem += "\n\n" + "\n".join(falhas[:5])
            messagebox.showwarning("Quarentena", mensagem, parent=janela)
        else:
            messagebox.showinfo("Quarentena", mensagem, parent=janela)

    except (OSError, sqlite3.Error) as erro:
        messagebox.showerror("Erro", str(erro), parent=janela)


def restaurar_interface():
    if not movimentacao_permitida():
        return
    try:
        plano = planejar_restauracao()

        if not plano:
            messagebox.showinfo(
                "Restauracao",
                "Nenhum arquivo para restaurar.",
                parent=janela
            )
            return

        arquivos = "\n".join(
            str(destino.relative_to(PASTA_TESTE))
            for arquivo, destino, hash_original in plano
        )

        confirmar = messagebox.askyesno(
            "Confirmar restauracao",
            f"Restaurar {len(plano)} arquivos?\n\n{arquivos}",
            parent=janela
        )

        if not confirmar:
            return

        restaurados, falhas = executar_restauracao(plano)

        exibir_analise()

        mensagem = (
            f"Arquivos restaurados: {restaurados}\n"
            f"Erros: {len(falhas)}"
        )

        if falhas:
            mensagem += "\n\n" + "\n".join(falhas[:5])
            messagebox.showwarning("Restauracao", mensagem, parent=janela)
        else:
            messagebox.showinfo("Restauracao", mensagem, parent=janela)

    except (OSError, sqlite3.Error) as erro:
        messagebox.showerror("Erro", str(erro), parent=janela)


def executar_acao_interface(planejar, executar, nome_acao, verbo, rotulo):
    if not movimentacao_permitida():
        return
    try:
        plano = planejar()

        if not plano:
            messagebox.showinfo(
                nome_acao, "Nenhum arquivo disponivel para esta operacao.",
                parent=janela
            )
            return

        base = PASTA_TESTE.parent
        arquivos = "\n".join(
            f"{origem.relative_to(base)} -> {destino.relative_to(base)}"
            for origem, destino, hash_original in plano
        )

        confirmar = messagebox.askyesno(
            nome_acao,
            f"{verbo} {len(plano)} arquivos?\n\n{arquivos}",
            parent=janela
        )

        if not confirmar:
            return

        quantidade, falhas = executar(plano)

        exibir_analise()

        mensagem = f"{rotulo}: {quantidade}\nErros: {len(falhas)}"

        if falhas:
            mensagem += "\n\n" + "\n".join(falhas[:5])
            messagebox.showwarning(nome_acao, mensagem, parent=janela)
        else:
            messagebox.showinfo(nome_acao, mensagem, parent=janela)

    except (OSError, ValueError, sqlite3.Error) as erro:
        messagebox.showerror(nome_acao, str(erro), parent=janela)


def organizar_interface():
    executar_acao_interface(
        planejar_organizacao,
        executar_organizacao,
        "Organizacao",
        "Organizar",
        "Arquivos organizados"
    )


def desfazer_interface():
    executar_acao_interface(
        planejar_reversao,
        executar_reversao,
        "Desfazer organizacao",
        "Devolver",
        "Arquivos restaurados"
    )


# Estilo da interface
estilo = ttk.Style()
estilo.theme_use("clam")

estilo.configure(
    "Treeview",
    background="#1e293b",
    foreground="white",
    fieldbackground="#1e293b",
    rowheight=32
)

estilo.configure(
    "Treeview.Heading",
    background="#334155",
    foreground="white",
    font=("Segoe UI", 10, "bold")
)


# Menu lateral
menu = tk.Frame(janela, bg="#1e293b", width=220)
menu.pack(side="left", fill="y")
menu.pack_propagate(False)

tk.Label(
    menu,
    text="FILE ORGANIZER",
    font=("Segoe UI", 14, "bold"),
    bg="#1e293b",
    fg="white"
).pack(pady=(30, 12))

rotulo_modo = tk.Label(
    menu,
    text="Modo de teste",
    font=("Segoe UI", 10),
    bg="#1e293b",
    fg="#94a3b8"
)
rotulo_modo.pack(pady=(0, 12))

# Leitura externa e operacoes de teste sao separadas.
botoes = [
    ("Analisar arquivos (teste)", exibir_analise, False),
    ("Selecionar pasta", selecionar_pasta, False),
    ("Consultar historico", exibir_historico, False),
    ("Mover duplicados", enviar_quarentena, True),
    ("Restaurar arquivos", restaurar_interface, True),
    ("Organizar por categoria", organizar_interface, True),
    ("Desfazer organizacao", desfazer_interface, True),
    ("Organizar Downloads (real)", abrir_downloads_real, False)
]

for texto, comando, movimentacao in botoes:
    botao = ttk.Button(menu, text=texto, command=comando)
    botao.pack(fill="x", padx=16, pady=6)
    botoes_menu.append(botao)
    if movimentacao:
        botoes_movimentacao.append(botao)

botao_teste = botoes_menu[0]

ttk.Button(
    menu,
    text="Sair",
    command=janela.destroy
).pack(side="bottom", fill="x", padx=20, pady=20)


# Painel principal
painel = tk.Frame(janela, bg="#0f172a")
painel.pack(side="left", fill="both", expand=True, padx=24, pady=24)

titulo = tk.Label(
    painel,
    text="Analise de arquivos",
    font=("Segoe UI", 22, "bold"),
    fg="white",
    bg="#0f172a"
)
titulo.pack(anchor="w")

indicador = tk.Label(
    painel,
    text="",
    font=("Segoe UI", 12),
    fg="#38bdf8",
    bg="#0f172a"
)
indicador.pack(fill="x", pady=(8, 15))
indicador.config(anchor="w", justify="left")

rotulo_pasta = tk.Label(
    painel,
    text="",
    font=("Segoe UI", 10),
    fg="#cbd5e1",
    bg="#0f172a",
    justify="left",
    anchor="w",
    wraplength=650
)
rotulo_pasta.pack(fill="x", pady=(0, 12))
def ajustar_rotulos(evento):
    largura = max(200, evento.width - 10)
    rotulo_pasta.configure(wraplength=largura)
    indicador.configure(wraplength=largura)

painel.bind("<Configure>", ajustar_rotulos)

# Busca por nome: pressione Enter ou Filtrar.
ferramentas = tk.Frame(painel, bg="#0f172a")
busca_var = tk.StringVar()
duplicados_var = tk.BooleanVar(value=False)

tk.Label(
    ferramentas, text="Pesquisar arquivo", bg="#0f172a",
    fg="#cbd5e1", font=("Segoe UI", 10)
).grid(row=0, column=0, sticky="w", pady=(0, 4))

campo_busca = ttk.Entry(ferramentas, textvariable=busca_var)
campo_busca.grid(row=1, column=0, sticky="ew", padx=(0, 8))
campo_busca.bind("<Return>", aplicar_filtro)

botao_filtrar = ttk.Button(ferramentas, text="Filtrar", command=aplicar_filtro)
botao_filtrar.grid(row=1, column=1, padx=(0, 8))

botao_limpar = ttk.Button(ferramentas, text="Limpar", command=limpar_filtro)
botao_limpar.grid(row=1, column=2, padx=(0, 8))

estilo.configure(
    "Filtro.TCheckbutton", background="#0f172a", foreground="#e2e8f0"
)
estilo.map(
    "Filtro.TCheckbutton",
    background=[("active", "#0f172a")],
    foreground=[("disabled", "#64748b")]
)
check_duplicados = ttk.Checkbutton(
    ferramentas, text="Somente duplicados",
    variable=duplicados_var, command=aplicar_filtro, style="Filtro.TCheckbutton"
)
check_duplicados.grid(row=2, column=0, sticky="w", pady=(8, 2))

# Acoes sobre os resultados, sem modificar os arquivos analisados.
acoes_lista = tk.Frame(ferramentas, bg="#0f172a")
acoes_lista.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(4, 2))
botao_detalhes = ttk.Button(
    acoes_lista, text="Detalhes do arquivo", command=abrir_detalhes
)
botao_detalhes.pack(side="left", padx=(0, 8))
botao_exportar = ttk.Button(
    acoes_lista, text="Exportar CSV", command=exportar_csv
)
botao_exportar.pack(side="left", padx=(0, 8))
botao_simular = ttk.Button(
    acoes_lista, text="Simular selecao", command=simular_selecao
)
botao_simular.pack(side="left")

tk.Label(
    ferramentas, text="Ctrl + clique para selecionar varias copias.",
    bg="#0f172a", fg="#94a3b8", font=("Segoe UI", 9)
).grid(row=4, column=0, columnspan=3, sticky="w", pady=(3, 0))

ferramentas.columnconfigure(0, weight=1)
controles_filtro = [
    campo_busca, botao_filtrar, botao_limpar, check_duplicados,
    botao_detalhes, botao_exportar, botao_simular
]

rotulo_exibicao = tk.Label(
    painel, text="", bg="#0f172a", fg="#94a3b8",
    font=("Segoe UI", 10), anchor="w"
)
progresso = ttk.Progressbar(painel, mode="indeterminate")

quadro_tabela = tk.Frame(painel, bg="#0f172a")
quadro_tabela.pack(fill="both", expand=True)

tabela = ttk.Treeview(quadro_tabela, show="headings", selectmode="extended")
tabela.bind("<<TreeviewSelect>>", atualizar_selecao)
tabela.bind("<Double-1>", abrir_detalhes)
tabela.bind("<Return>", lambda evento: abrir_detalhes())
tabela.tag_configure("duplicado", background="#49351e", foreground="#fde68a")
tabela.tag_configure("erro", background="#422535", foreground="#fecdd3")
tabela.tag_configure("referencia", background="#163a35", foreground="#bbf7d0")


barra_vertical = ttk.Scrollbar(
    quadro_tabela, orient="vertical", command=tabela.yview
)

barra_horizontal = ttk.Scrollbar(
    quadro_tabela, orient="horizontal", command=tabela.xview
)

tabela.configure(
    yscrollcommand=barra_vertical.set,
    xscrollcommand=barra_horizontal.set
)

tabela.grid(row=0, column=0, sticky="nsew")
barra_vertical.grid(row=0, column=1, sticky="ns")
barra_horizontal.grid(row=1, column=0, sticky="ew")

quadro_tabela.rowconfigure(0, weight=1)
quadro_tabela.columnconfigure(0, weight=1)

exibir_analise()

janela.mainloop()
