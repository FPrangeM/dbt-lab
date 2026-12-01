
import json
import pandas as pd
import duckdb
import os
from dotenv import load_dotenv
from tabulate import tabulate
import requests
from datetime import datetime, timezone


# ====================================================================
# Configurações

arquivo_env = '/home/prange/Documentos/repos/dbt-lab/.env'
load_dotenv(arquivo_env)

webhook = os.environ.get("SLACK_WEBHOOK_URL")
db_path = os.environ.get("DB_PATH")


# ====================================================================
base = 'Qualidade dos Dados | Base RH'


# ====================================================================
# Função para gerar a barra de progresso

def gerar_barra_progresso(aprovados, total):

    if total == 0:
        return ""

    segmentos = []

    for i in range(total):
        if i < aprovados:
            segmentos.append("🟩")
        else:
            segmentos.append("🟧")

    return "  ".join(segmentos)


# ====================================================================
# Verificar os resultados dos testes

with open(
    '/home/prange/Documentos/repos/dbt-lab/dbt_lab/target/run_results.json',
    'r'
) as arquivo:
    run_results = json.load(arquivo)

df_status = pd.DataFrame(run_results['results'])
df_status = df_status[['unique_id', 'status']]


with open(
    '/home/prange/Documentos/repos/dbt-lab/dbt_lab/target/manifest.json',
    'r'
) as arquivo:
    manifest = json.load(arquivo)

df_modelos = pd.DataFrame(manifest['nodes'].values())

df_modelos = df_modelos[
    ['unique_id', 'tags', 'meta', 'relation_name']
]

df_modelos = df_modelos[
    df_modelos['tags'].apply(lambda tags: 'rh' in tags)
]

df_meta = pd.json_normalize(df_modelos['meta'], sep='_')

df_modelos = pd.concat(
    [
        df_modelos.drop(columns='meta').reset_index(drop=True),
        df_meta.reset_index(drop=True)
    ],
    axis=1
)

df_geral = pd.merge(
    df_modelos,
    df_status,
    on='unique_id',
    how='left'
)

df_geral = df_geral[df_geral['status'] == 'warn']


# ====================================================================
# Construção da mensagem no Slack

slack_blocks = []

agora = datetime.now()
data_formatada = agora.strftime('%d/%m/%Y %H:%M')
hora_formatada = agora.strftime('%H:%M')

# ====================================================================
# Contadores

qtd_problemas = len(df_geral)

qtd_total_controles = 3

qtd_aprovados = qtd_total_controles - qtd_problemas

percentual = (
    round(qtd_aprovados / qtd_total_controles * 100)
    if qtd_total_controles > 0 else 0
)

sucesso = qtd_problemas == 0

# Barra de progresso
barra_progresso = gerar_barra_progresso(
    qtd_aprovados,
    qtd_total_controles
)


# ====================================================================
# Cabeçalho

slack_blocks.append({
    "type": "context",
    "elements": [
        {
            "type": "mrkdwn",
            "text": (
                "*MONITORAMENTO DE QUALIDADE*"
            )
        }
    ]
})

slack_blocks.append({
    "type": "header",
    "text": {
        "type": "plain_text",
        "text": base,
        "emoji": True
    }
})

slack_blocks.append({
    "type": "context",
    "elements": [
        {
            "type": "mrkdwn",
            "text": (
                f"📅 {data_formatada}"
                f"   •   🕒 {hora_formatada}"
                "   •   ⚙️ Execução automatizada"
            )
        }
    ]
})

slack_blocks.append({"type": "divider"})

# ====================================================================
# Indicador principal com barra de progresso

if sucesso:

    slack_blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": (
                f"🟢 *{percentual}%*   *Controles aprovados*\n"
                f"{qtd_aprovados} de {qtd_total_controles} "
                "controles atendidos\n\n"
                f"{barra_progresso}"
            )
        }
    })

    slack_blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": (
                "✅ *Resultado da validação*\n"
                "Todos os testes de qualidade foram executados "
                "com sucesso. Não foram identificados registros "
                "fora dos critérios estabelecidos.\n\n"
                "🎯 *Base validada e pronta para consumo.*"
            )
        }
    })

else:

    slack_blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": (
                f"🟠 *{percentual}%*   *Controles aprovados*\n"
                f"{qtd_aprovados} de {qtd_total_controles} "
                "controles atendidos\n\n"
                f"{barra_progresso}"
            )
        }
    })

    slack_blocks.append({"type": "divider"})
    
    slack_blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": "🔎 *O que precisa ser corrigido*"
        }
    })

    # slack_blocks.append({
    #     "type": "section",
    #     "text": {
    #         "type": "mrkdwn",
    #         "text": (
    #             f"⚠️ *{qtd_problemas} regras com inconsistências*"
    #         )
    #     }
    # })



# ====================================================================
# Extrair os itens do Audit e montar os blocos

with duckdb.connect(db_path) as conn:

    for indice, unique_id in enumerate(
        df_geral['unique_id'], start=1
    ):

        model_info = df_geral[
            df_geral['unique_id'] == unique_id
        ]

        audit_table = model_info['relation_name'].iloc[0]
        sample_columns = model_info['sample_columns'].iloc[0]

        # Título do teste obtido do metadata
        audit_title = model_info['title'].iloc[0]

        querystr = f"""
        SELECT
            {", ".join(sample_columns)}
        FROM
            {audit_table}
        """

        result_df = conn.query(querystr).df()

        # Mascaramento de CPF
        if 'CPF' in result_df.columns:
            result_df['CPF'] = (
                '***.***.'
                + result_df['CPF'].astype(str).str[8:11]
                + '-**'
            )

        result_df = result_df.astype(str).fillna("-")

        # Gerando a tabela original
        tabela_txt = tabulate(
            result_df,
            headers='keys',
            tablefmt='simple',
            showindex=False,
            disable_numparse=True
        )

        # Título do teste
        # slack_blocks.append({
        #     "type": "section",
        #     "text": {
        #         "type": "mrkdwn",
        #         "text": (
        #             f"*{indice}. {audit_title}*\n"
        #             f"_{len(result_df)} registros_"
        #         )
        #     }
        # })

        # Adiciona o título do teste no Slack
        slack_blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"🔴 *{audit_title}*"
            }
        })

        slack_blocks.append({
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"*Registros*: {len(result_df)}"
                }
            ]
        })




        # Tabela original
        slack_blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"```\n{tabela_txt}\n```"
            }
        })

        slack_blocks.append({"type": "divider"})


# ====================================================================
# Rodapé

slack_blocks.append({
    "type": "context",
    "elements": [{
        "type": "mrkdwn",
        "text": "_Relatório automático de qualidade de dados_"
    }]
})


# ====================================================================
# Enviar para o Slack

payload = {
    "blocks": slack_blocks
}

if webhook:

    response = requests.post(
        webhook,
        data=json.dumps(payload),
        headers={'Content-Type': 'application/json'},
        timeout=30
    )

    if response.status_code == 200:
        print("Mensagem enviada com sucesso para o Slack!")

    else:
        print(
            f"Erro ao enviar para o Slack. "
            f"Status: {response.status_code}, "
            f"Resposta: {response.text}"
        )

else:
    print("Webhook do Slack não configurado no .env")
