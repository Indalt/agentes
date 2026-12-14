"""Testes das regras comuns a todos os CLIs (SPEC §12: E1–E5).

Contrato de `cli/comum.py` que estes testes definem:
  Recusado(Exception)                      motivo da recusa em str(e)
  STATUS = ("ok", "parcial", "erro", "precisa_decisao")
  CAMPOS_SAIDA = (status, resumo, proposta, arquivos_alterados, perguntas, proximo_passo)
  CAMPOS_REGISTRO = (os 18 campos da SPEC §9.4)
  pausado(raiz) -> bool
  checar_projeto(raiz, caminho) -> Path    levanta Recusado
  validar_saida(d) -> list[str]            lista vazia = válido
  saida(status, resumo, **resto) -> dict   monta um contrato válido
  registrar(raiz, **campos) -> dict        acrescenta 1 linha em cli/registro.jsonl
"""
import json
import unittest
from pathlib import Path

from apoio import RAIZ_REAL, CasoComRaiz, carregar

CAMPOS_SAIDA = ("status", "resumo", "proposta", "arquivos_alterados", "perguntas", "proximo_passo")
STATUS = ("ok", "parcial", "erro", "precisa_decisao")
CAMPOS_REGISTRO = (
    "data", "ambiente", "bot", "projeto", "tempo", "pedido_resumo", "comando", "versao",
    "modelo", "duracao_s", "status", "arquivos_alterados", "cota_antes", "cota_depois", "taxa_hora",
    "aceito", "minutos_poupados", "observacao", "custo_brl", "tokens_entrada", "tokens_saida",
    "bytes_entrada", "requisicoes",
)


def comum():
    return carregar("cli/comum.py", "comum")


def contrato_valido(**troca):
    d = {
        "status": "ok",
        "resumo": "feito",
        "proposta": "",
        "arquivos_alterados": [],
        "perguntas": [],
        "proximo_passo": "",
    }
    d.update(troca)
    return d


class E1Estrutura(unittest.TestCase):
    """E1: a estrutura da SPEC §5 existe."""

    def test_pecas_da_fase_1_existem(self):
        faltam = [
            rel
            for rel in ("cli/comum.py", "cli/medicao.py", "cli/radiografia.py", "cli/projetos.json",
                        "cli/saida.schema.json", "cli/colab/colab.py", "cli/colab/config.json", "cli/colab/sonda.py")
            if not (RAIZ_REAL / rel).is_file()
        ]
        self.assertEqual(faltam, [], f"ainda não criados: {faltam}")

    def test_projetos_json_tem_permitidos_e_excluidos(self):
        caminho = RAIZ_REAL / "cli" / "projetos.json"
        self.assertTrue(caminho.is_file(), "ainda não criado: cli/projetos.json")
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        self.assertIsInstance(dados.get("permitidos"), list)
        self.assertIsInstance(dados.get("excluidos"), list)
        self.assertTrue(all(isinstance(p, str) and p.strip() for p in dados["permitidos"]))
        self.assertTrue(all(isinstance(p, str) and p.strip() for p in dados["excluidos"]))
        # Nenhum caminho permitido pode apontar para pastas de credenciais do usuário.
        c = comum()
        casa = Path.home().resolve()
        for p in dados["permitidos"]:
            alvo = Path(p).resolve()
            for cred in c.CREDENCIAIS:
                self.assertFalse(alvo.is_relative_to((casa / cred).resolve()), f"credencial em permitidos: {p}")

    def test_config_do_colab_tem_versao_fixada(self):
        caminho = RAIZ_REAL / "cli" / "colab" / "config.json"
        self.assertTrue(caminho.is_file(), "ainda não criado: cli/colab/config.json")
        cfg = json.loads(caminho.read_text(encoding="utf-8"))
        self.assertIsInstance(cfg.get("comando"), list)
        self.assertRegex(cfg.get("versao_fixada", ""), r"^\d+\.\d+\.\d+$")
        self.assertGreater(cfg.get("timeout_ocioso_s", 0), 0)
        self.assertGreater(cfg.get("timeout_total_s", 0), 0)
        self.assertGreater(cfg.get("teto_unidades_por_execucao", 0), 0)

    def test_skill_teoria_sistemas_existe_e_eh_protocolo_operacional(self):
        skill = RAIZ_REAL / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
        self.assertTrue(skill.is_file(), f"ainda não criado: {skill}")
        texto = skill.read_text(encoding="utf-8")
        for termo in ("Etapa 1", "Etapa 2", "Etapa 3", "Etapa 4", "Etapa 5",
                      "Snowden", "Cynefin", "Meadows", "Ashby", "Klein", "Goodhart",
                      "Aplicação Silenciosa"):
            self.assertIn(termo, texto, f"faltou {termo} no protocolo operacional da skill")
        self.assertIn("proibido mencionar", texto.lower(), "faltou proibição explícita de mencionar autores/protocolo em /saida")
        for residuo in ("autoajuda", "vídeo", "YouTube"):
            self.assertNotIn(residuo.lower(), texto.lower(), f"resíduo de conversa na skill: {residuo}")
        spec_txt = (RAIZ_REAL / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("teoria-sistemas-desenvolvimento", spec_txt)
        self.assertIn("hermes_colab.py", spec_txt)

    def test_higiene_sem_nomes_pessoais_nem_acoplamento_externo(self):
        """D-025: documentação, skill, código e testes da central AGENTES não podem conter nomes próprios
        do usuário nem dependências/referências fixas a outros projetos."""
        import re
        termos_proibidos = (
            "vicente", "alqui", "editais-suite", "arquitetura_egm", "cultura líquida", "cultura liquida",
            "reviewbr", "cajuína", "cajuina", "isacmeyer", "intimacao", "alugueis", "estudio-manuscritos",
        )
        padrao = re.compile("|".join(re.escape(t) for t in termos_proibidos), re.IGNORECASE)
        alvos = [
            RAIZ_REAL / "SPEC.md",
            RAIZ_REAL / "CLAUDE.md",
            RAIZ_REAL / "perguntas.respostas.md",
            RAIZ_REAL / "MANUTENCAO.md",
            RAIZ_REAL / "RETOMAR.md",
            RAIZ_REAL / "cli/colab/config.json",
            RAIZ_REAL / "cli/conteiner/config.json",
            *sorted((RAIZ_REAL / "bots").rglob("*.md")),
            *sorted((RAIZ_REAL / "cli").rglob("*.py")),
            *sorted((RAIZ_REAL / "cli/conteiner/bots").glob("*.json")),
            *sorted(p for p in (RAIZ_REAL / "testes").glob("*.py") if p.name != "test_comum.py"),
        ]
        violacoes = []
        for arq in alvos:
            if not arq.is_file():
                continue
            for num, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
                m = padrao.search(linha)
                if m:
                    violacoes.append(f"{arq.relative_to(RAIZ_REAL).as_posix()}:{num} -> {m.group(0)!r}")
        self.assertEqual(violacoes, [], "acoplamentos ou nomes pessoais encontrados:\n" + "\n".join(violacoes[:20]))


class E2Contrato(unittest.TestCase):
    """E2: contrato de saída da SPEC §9.3."""

    def test_schema_json_bate_com_a_spec(self):
        caminho = RAIZ_REAL / "cli" / "saida.schema.json"
        self.assertTrue(caminho.is_file(), "ainda não criado: cli/saida.schema.json")
        schema = json.loads(caminho.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["required"]), set(CAMPOS_SAIDA))
        self.assertEqual(set(schema["properties"]["status"]["enum"]), set(STATUS))
        self.assertIs(schema.get("additionalProperties"), False)

    def test_constantes(self):
        c = comum()
        self.assertEqual(tuple(c.STATUS), STATUS)
        self.assertEqual(tuple(c.CAMPOS_SAIDA), CAMPOS_SAIDA)

    def test_contrato_valido_passa(self):
        self.assertEqual(comum().validar_saida(contrato_valido()), [])

    def test_status_fora_da_lista_falha(self):
        self.assertTrue(comum().validar_saida(contrato_valido(status="feito")))

    def test_campo_faltando_falha(self):
        d = contrato_valido()
        del d["perguntas"]
        self.assertTrue(comum().validar_saida(d))

    def test_campo_a_mais_falha(self):
        self.assertTrue(comum().validar_saida(contrato_valido(extra="x")))

    def test_resumo_com_mais_de_5_linhas_falha(self):
        self.assertTrue(comum().validar_saida(contrato_valido(resumo="1\n2\n3\n4\n5\n6")))

    def test_resumo_gigante_em_bytes_falha_e_saida_corta(self):
        c = comum()
        self.assertTrue(c.validar_saida(contrato_valido(resumo="a" * 10_000)))
        d = c.saida("ok", "b" * 10_000)
        self.assertEqual(c.validar_saida(d), [])
        self.assertLessEqual(len(d["resumo"].encode("utf-8")), 4096)

    def test_listas_precisam_ser_de_texto(self):
        self.assertTrue(comum().validar_saida(contrato_valido(arquivos_alterados="a.txt")))
        self.assertTrue(comum().validar_saida(contrato_valido(perguntas=[1])))

    def test_saida_monta_contrato_valido(self):
        c = comum()
        d = c.saida("erro", "deu ruim")
        self.assertEqual(c.validar_saida(d), [])
        self.assertEqual(d["status"], "erro")


class E3Pausado(CasoComRaiz):
    """E3: o arquivo PAUSADO para tudo."""

    def test_sem_arquivo_nao_esta_pausado(self):
        self.assertFalse(comum().pausado(self.r.raiz))

    def test_com_arquivo_esta_pausado(self):
        (self.r.raiz / "PAUSADO").write_text("", encoding="utf-8")
        self.assertTrue(comum().pausado(self.r.raiz))


class E4Projetos(CasoComRaiz):
    """E4: só projeto permitido; excluído vence; credenciais nunca."""

    def test_permitido_passa(self):
        self.assertEqual(Path(comum().checar_projeto(self.r.raiz, self.r.ok)).resolve(), self.r.ok.resolve())

    def test_subpasta_de_permitido_passa(self):
        sub = self.r.ok / "dados"
        sub.mkdir()
        comum().checar_projeto(self.r.raiz, sub)

    def test_fora_da_lista_recusa(self):
        c = comum()
        with self.assertRaises(c.Recusado):
            c.checar_projeto(self.r.raiz, self.r.fora)

    def test_excluido_vence_permitido(self):
        c = comum()
        with self.assertRaises(c.Recusado):
            c.checar_projeto(self.r.raiz, self.r.secreto)

    def test_nome_parecido_nao_engana(self):
        # "ok-falso" começa com "ok" mas não está dentro de "ok"
        parecido = self.r.raiz / "projetos" / "ok-falso"
        parecido.mkdir()
        c = comum()
        with self.assertRaises(c.Recusado):
            c.checar_projeto(self.r.raiz, parecido)

    def test_subida_de_pasta_nao_engana(self):
        c = comum()
        with self.assertRaises(c.Recusado):
            c.checar_projeto(self.r.raiz, self.r.ok / ".." / "fora")

    def test_pasta_de_credenciais_sempre_recusa(self):
        c = comum()
        ssh = Path.home() / ".ssh"
        # mesmo que alguém a coloque nos permitidos
        self.r.escrever_json("cli/projetos.json", {"permitidos": [str(ssh), str(self.r.ok)], "excluidos": []})
        with self.assertRaises(c.Recusado):
            c.checar_projeto(self.r.raiz, ssh)


class E5Registro(CasoComRaiz):
    """E5: uma linha por execução, com os campos da SPEC §9.4."""

    def test_campos(self):
        self.assertEqual(tuple(comum().CAMPOS_REGISTRO), CAMPOS_REGISTRO)

    def test_grava_uma_linha_com_todos_os_campos(self):
        comum().registrar(self.r.raiz, ambiente="colab", bot="g-teste", projeto=str(self.r.ok), status="ok")
        linhas = self.r.registro()
        self.assertEqual(len(linhas), 1)
        self.assertEqual(set(linhas[0]), set(CAMPOS_REGISTRO))
        self.assertTrue(linhas[0]["data"])
        self.assertIsNone(linhas[0]["aceito"])
        self.assertIsNone(linhas[0]["minutos_poupados"])

    def test_acrescenta_sem_apagar(self):
        c = comum()
        c.registrar(self.r.raiz, ambiente="colab", bot="a", projeto="p", status="ok")
        c.registrar(self.r.raiz, ambiente="colab", bot="b", projeto="p", status="erro")
        self.assertEqual([l["bot"] for l in self.r.registro()], ["a", "b"])

    def test_pedido_resumo_cortado_em_120(self):
        comum().registrar(self.r.raiz, ambiente="colab", bot="a", projeto="p", status="ok", pedido_resumo="x" * 500)
        self.assertLessEqual(len(self.r.registro()[0]["pedido_resumo"]), 120)

    def test_campo_desconhecido_recusado(self):
        with self.assertRaises(ValueError):
            comum().registrar(self.r.raiz, ambiente="colab", bot="a", projeto="p", status="ok", prompt="tudo")

    def test_campos_obrigatorios(self):
        with self.assertRaises(ValueError):
            comum().registrar(self.r.raiz, bot="a", projeto="p", status="ok")  # falta ambiente

    def test_utf8_legivel(self):
        comum().registrar(self.r.raiz, ambiente="colab", bot="a", projeto="p", status="ok", observacao="ação")
        self.assertIn("ação", self.r.registro_bruto())


class E6DependenciaSkillSistemas(CasoComRaiz):
    """D-025: comum.exigir_skill_sistemas valida presença e integridade do protocolo operacional."""

    def test_valida_skill_integra_e_recusa_ausente_ou_incompleta(self):
        c = comum()
        texto = c.exigir_skill_sistemas(self.r.raiz)
        self.assertIn("Etapa 1", texto)

        arq = self.r.raiz / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
        arq.write_text("# Rascunho incompleto\n", encoding="utf-8")
        with self.assertRaises(c.Recusado):
            c.exigir_skill_sistemas(self.r.raiz)

        arq.unlink()
        with self.assertRaises(c.Recusado):
            c.exigir_skill_sistemas(self.r.raiz)
        composto = c.compor_chamado_agente("Refatorar módulo X", "/entrada/teoria-sistemas-desenvolvimento.md", texto)
        self.assertIn("PROTOCOLO OPERACIONAL OBRIGATÓRIO", composto)
        self.assertIn("Etapa 1", composto)
        self.assertIn("Refatorar módulo X", composto)


if __name__ == "__main__":
    unittest.main()
