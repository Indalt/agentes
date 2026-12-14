"""Testes da medição contínua em 3 níveis, trava pré-voo e diagnóstico acionável (D-007, D-025).

Garantem, a custo zero:
- M1 (Herança em 3 níveis): sem histórico usa base física do modelo (nível 3, margem 1.35); em projeto novo herda
  a métrica real do mesmo bot/modelo em projetos anteriores (nível 2, margem 1.30); quando o projeto já tem medição
  própria daquele bot/modelo, prevalece a métrica específica do projeto (nível 1, margem 1.20);
- M2 (Trava pré-voo no Colab em 0 s): recusa antes de ligar a GPU se o pedido exceder a janela máxima de contexto do
  modelo aberto (evitando gastar ~10 min de boot para descobrir inviabilidade) ou se as unidades restantes do teto do
  projeto não cobrirem sequer o preparo + execução mínima;
- M3 (Diagnóstico acionável sem reduzir o trabalho): quando um chamado esbarra em teto por múltiplas voltas, calcula
  automaticamente a partir da medida real o orçamento com margem para concluir 100% do volume em 1 volta direta vs.
  em múltiplas voltas, além de informar a viabilidade real no Colab.
"""
import json
import unittest

from apoio import CasoComRaiz, carregar


def medicao():
    return carregar("cli/medicao.py", "medicao")


def comum():
    return carregar("cli/comum.py", "comum")


class M1HerancaTresNiveis(CasoComRaiz):
    def test_evolui_do_fisico_para_geral_e_para_especifico_do_projeto(self):
        m = medicao()
        c = comum()

        # Nível 3: nenhum histórico ainda -> base física do modelo
        cal3 = m.calibrar(self.r.raiz, self.r.ok, "hermes-alto", "gemini-4-hydrogen")
        self.assertEqual(cal3["nivel"], "fisico_base")
        self.assertAlmostEqual(cal3["margem"], 1.35)

        # Registra trabalho real em OUTRO projeto com densidade alta (0.40 tokens/byte: ex. JSON denso)
        outro = self.r.raiz / "projetos" / "outro_sistema"
        outro.mkdir(parents=True)
        c.registrar(
            self.r.raiz,
            ambiente="conteiner",
            bot="hermes-alto",
            projeto=str(outro),
            modelo="gemini-4-hydrogen",
            status="ok",
            bytes_entrada=100_000,
            requisicoes=1,
            tokens_entrada=40_000,
            tokens_saida=5_000,
            custo_brl=0.63,
            duracao_s=40.0,
        )

        # Nível 2: projeto novo (self.r.ok) já começa herdando o aprendizado real dos anteriores
        cal2 = m.calibrar(self.r.raiz, self.r.ok, "hermes-alto", "gemini-4-hydrogen")
        self.assertEqual(cal2["nivel"], "bot_geral")
        self.assertAlmostEqual(cal2["margem"], 1.30)
        self.assertAlmostEqual(cal2["tokens_por_byte"], 0.40, places=2)

        # Registra trabalho real no PRÓPRIO projeto (self.r.ok) com densidade de prosa (0.26 tokens/byte)
        c.registrar(
            self.r.raiz,
            ambiente="conteiner",
            bot="hermes-alto",
            projeto=str(self.r.ok),
            modelo="gemini-4-hydrogen",
            status="ok",
            bytes_entrada=200_000,
            requisicoes=2,
            tokens_entrada=104_000,  # 52.000 por volta -> 0.26 tokens/byte
            tokens_saida=9_000,
            custo_brl=1.45,
            duracao_s=75.0,
        )

        # Nível 1: métrica específica do próprio projeto + trabalho prevalece sobre a geral
        cal1 = m.calibrar(self.r.raiz, self.r.ok, "hermes-alto", "gemini-4-hydrogen")
        self.assertEqual(cal1["nivel"], "projeto+bot")
        self.assertAlmostEqual(cal1["margem"], 1.20)
        self.assertAlmostEqual(cal1["tokens_por_byte"], 0.26, places=2)


class M2PreVooColabZeroSegundos(CasoComRaiz):
    def test_barra_contexto_acima_da_janela_antes_de_ligar_gpu(self):
        m = medicao()
        # 580 KB (~162 mil tokens) excede a janela de 32.768 tokens do Qwen2.5-Coder-32B-Instruct-AWQ
        with self.assertRaises(comum().Recusado) as ctx:
            m.validar_viabilidade_colab(
                self.r.raiz,
                projeto=self.r.ok,
                tarefas=[{"id": "T1", "pedido": "x" * 580_000}],
                modelo="Qwen/Qwen2.5-Coder-32B-Instruct-AWQ",
                gpu="G4",
                unidades_restantes=20.0,
            )
        self.assertIn("janela", str(ctx.exception).lower())
        self.assertIn("T1", str(ctx.exception))

    def test_barra_unidades_insuficientes_para_preparo_da_vm(self):
        m = medicao()
        # Com apenas 0.3 unidades restantes, uma placa G4 (~8.5 unid./h => ~1.3 unid. só nos 9 min de boot) não conclui
        with self.assertRaises(comum().Recusado) as ctx:
            m.validar_viabilidade_colab(
                self.r.raiz,
                projeto=self.r.ok,
                tarefas=[{"id": "T1", "pedido": "tarefa curta"}],
                modelo="Qwen/Qwen2.5-Coder-32B-Instruct-AWQ",
                gpu="G4",
                unidades_restantes=0.3,
            )
        self.assertIn("unidades", str(ctx.exception).lower())


class M3DiagnosticoAcionavelSemReduzirTrabalho(CasoComRaiz):
    def test_prescreve_orcamento_para_concluir_100_por_cento_do_volume(self):
        m = medicao()
        # Caso real análogo à sonda T1: 582 KB, 2+ voltas somaram 368.804 tokens de entrada e bateram teto de R$ 3,00
        diag = m.diagnosticar_limite_api(
            self.r.raiz,
            projeto=self.r.ok,
            bot="hermes-alto",
            modelo="gemini-4-hydrogen",
            bytes_entrada=582_107,
            uso={"requisicoes": 2, "tokens_entrada": 368_804, "tokens_saida": 683, "custo_brl": 3.6291,
                 "teto_atingido": True},
            preco_usd_m={"entrada": 1.5, "saida": 7.5},
            cambio=6.5,
            teto_atual_brl=3.0,
        )
        self.assertIn("1 volta direta", diag)
        self.assertIn("sem reduzir", diag.lower())
        self.assertIn("colab", diag.lower())
        self.assertGreater(m.extrair_valores_diagnostico(diag)["teto_multivoltas_brl"],
                           m.extrair_valores_diagnostico(diag)["teto_1_volta_brl"])


class M4SelecaoPlacaPorModeloECusto(CasoComRaiz):
    def test_seleciona_e_ordena_gpus_viaveis_por_vram_preferencia_e_custo(self):
        m = medicao()
        tarefas = [{"id": "T1", "pedido": "tarefa curta"}]

        # Modelo 32B precisa >= 24 GB VRAM -> exclui T4 (15 GB) e L4 (22.5 GB); A100 (6.80/h) vence G4 (8.50/h)
        auto_32b = m.ordenar_gpus_viaveis(
            self.r.raiz, self.r.ok, tarefas,
            modelo="Qwen/Qwen2.5-Coder-32B-Instruct-AWQ",
            gpu_preferida="auto",
            unidades_restantes=20.0,
        )
        self.assertEqual(auto_32b, ["A100", "G4"])

        pref_g4 = m.ordenar_gpus_viaveis(
            self.r.raiz, self.r.ok, tarefas,
            modelo="Qwen/Qwen2.5-Coder-32B-Instruct-AWQ",
            gpu_preferida="G4",
            unidades_restantes=20.0,
        )
        self.assertEqual(pref_g4, ["G4", "A100"])

        # Modelo 14B-AWQ + KV cache exige 22 GB VRAM (exclui T4 de 15 GB; L4 vem primeiro pelo menor custo)
        auto_14b = m.ordenar_gpus_viaveis(
            self.r.raiz, self.r.ok, tarefas,
            modelo="Qwen/Qwen2.5-14B-Instruct-AWQ",
            gpu_preferida=None,
            unidades_restantes=20.0,
        )
        self.assertNotIn("T4", auto_14b)
        self.assertEqual(auto_14b[0], "L4")


if __name__ == "__main__":
    unittest.main()
