"""Testes independentes: não usam Downloads nem arquivos pessoais."""

import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import banco
import homologacao
import organizar_downloads as motor
from leitura_segura import analisar_somente_leitura, validar_pasta
from painel_simples import analisar_grupos, preparar_organizacao, salvar_relatorio, selecao_inicial

BASE = Path(__file__).resolve().parents[1]


class TestSmartFileOrganizer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".sfo_teste_", dir=BASE)
        self.addCleanup(self.temp.cleanup)
        self.raiz = Path(self.temp.name) / "amostras"
        self.raiz.mkdir()

    def escrever(self, nome, conteudo):
        p = self.raiz / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(conteudo)
        return p

    def test_analise_recursiva_e_csv(self):
        self.escrever("a.txt", b"conteudo identico")
        self.escrever("sub/b.txt", b"conteudo identico")
        self.escrever("c.txt", b"outro")
        self.escrever(".controle/backup.txt", b"conteudo identico")
        resultado = analisar_somente_leitura(self.raiz)
        self.assertEqual(len(resultado["arquivos"]), 3)
        self.assertEqual(resultado["duplicados"], 1)
        self.assertEqual(resultado["ignorados"], 1)
        self.assertFalse(resultado["erros"])
        arquivos, refs = analisar_grupos(resultado)
        self.assertEqual(len(refs), 1)
        csv_path = Path(self.temp.name) / "saida.csv"
        salvar_relatorio(csv_path, self.raiz, arquivos, refs)
        with csv_path.open(encoding="utf-8-sig", newline="") as arquivo:
            linhas = list(csv.DictReader(arquivo, delimiter=";"))
        self.assertEqual(len(linhas), 3)
        self.assertEqual(sum(r["Status"] == "DUPLICADO" for r in linhas), 1)
        with self.assertRaises(FileExistsError):
            salvar_relatorio(csv_path, self.raiz, arquivos, refs)
        self.assertEqual((self.raiz / "sub/b.txt").read_bytes(), b"conteudo identico")

    def test_previa_por_assunto_e_protecao_de_codigo(self):
        for nome, conteudo in (
            ("Aula Python.pdf", b"aula"),
            ("Condicionais.ipynb", b"notebook"),
            ("site.php", b"codigo"),
            ("foto.png", b"foto"),
            ("sub/a.txt", b"intacto"),
        ):
            self.escrever(nome, conteudo)
        with patch.object(motor, "DOWNLOADS", self.raiz), patch.object(motor, "IDADE_MINIMA", -1):
            itens, ignorados, erros = preparar_organizacao()
        categorias = {i.nome: i.categoria for i in itens}
        self.assertEqual(categorias["Aula Python.pdf"], "Assuntos/Aulas/Documentos")
        self.assertEqual(categorias["Condicionais.ipynb"], "Assuntos/Aulas/Programacao")
        self.assertEqual(categorias["foto.png"], "Assuntos/Fotos")
        self.assertNotIn("sub/a.txt", categorias)
        self.assertFalse(erros)
        self.assertGreaterEqual(ignorados, 1)
        self.assertNotIn("site.php", {i.nome for i in selecao_inicial(itens, "assunto")})
        self.assertTrue((self.raiz / "site.php").exists())

    def test_previa_quarentena_preserva_referencia(self):
        self.escrever("a.txt", b"copia")
        self.escrever("b.txt", b"copia")
        self.escrever("c.txt", b"outra")
        with patch.object(motor, "DOWNLOADS", self.raiz), patch.object(motor, "IDADE_MINIMA", -1):
            itens, _, erros = motor.previa("quarentena")
        self.assertFalse(erros)
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0].nome, "b.txt")
        self.assertEqual(itens[0].referencia, "a.txt")
        self.assertTrue((self.raiz / "a.txt").exists())
        self.assertTrue((self.raiz / "b.txt").exists())

    def test_limites_de_lote_e_raiz_bloqueada(self):
        itens = [motor.ItemPlano(f"{i}.txt", "Documentos", 1, ()) for i in range(110)]
        self.assertEqual(len(selecao_inicial(itens, "assunto")), motor.MAX_ARQUIVOS)
        excede = motor.ItemPlano("enorme.txt", "Documentos", motor.MAX_BYTES + 1, ())
        self.assertEqual(selecao_inicial([excede], "assunto"), [])
        with self.assertRaises(ValueError):
            validar_pasta(Path(self.raiz.anchor))

    def test_historico_sqlite(self):
        import sqlite3
        from contextlib import closing

        caminho = Path(self.temp.name) / "teste.db"
        with patch.object(banco, "BANCO", caminho):
            id_registro = banco.registrar_movimentacao("TESTE", "a", "b", None, "PENDENTE")
            banco.atualizar_status(id_registro, "CONCLUIDO")
        with closing(sqlite3.connect(caminho)) as con:
            status = con.execute("SELECT status FROM movimentacoes WHERE id=?", (id_registro,)).fetchone()[0]
        self.assertEqual(status, "CONCLUIDO")

    def test_homologacao_quarentena_e_restauracao(self):
        import sqlite3
        from contextlib import closing

        with patch.object(homologacao, "BASE", self.raiz):
            sessao = homologacao.criar_sessao()
            with closing(sqlite3.connect(sessao / homologacao.NOME_BANCO)) as con:
                for nome, ref in homologacao.COPIAS.items():
                    homologacao.executar(con, sessao, "QUARENTENA", nome)
                    self.assertEqual((sessao / "origem" / ref).read_bytes(), homologacao.AMOSTRAS[ref])
                    self.assertFalse((sessao / "origem" / nome).exists())
                    self.assertEqual((sessao / "quarentena" / nome).read_bytes(), homologacao.AMOSTRAS[nome])
                    homologacao.executar(con, sessao, "RESTAURACAO", nome)
                    self.assertEqual((sessao / "origem" / nome).read_bytes(), homologacao.AMOSTRAS[nome])
                    self.assertFalse((sessao / "quarentena" / nome).exists())

    @unittest.skipUnless(os.name == "nt", "Motor de movimentação real usa semântica do Windows")
    def test_motor_windows_com_amostras(self):
        self.escrever("aula.txt", b"arquivo ficticio")
        with patch.object(motor, "DOWNLOADS", self.raiz), patch.object(motor, "IDADE_MINIMA", -1):
            itens, _, erros = motor.previa("assunto")
            self.assertEqual(erros, [])
            sessao = motor.destino_inicial("assunto")
            self.assertEqual(motor.executar_plano(sessao, itens, "assunto"), (1, []))
            self.assertEqual(motor.listar_restauraveis(sessao)[0][0], "aula.txt")
            self.assertEqual(motor.restaurar(sessao, ["aula.txt"]), (1, []))
            self.assertEqual((self.raiz / "aula.txt").read_bytes(), b"arquivo ficticio")


if __name__ == "__main__":
    unittest.main()
