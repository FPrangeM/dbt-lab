
import json
import os
import pandas as pd
import duckdb
import requests

from dotenv import load_dotenv
from tabulate import tabulate
from datetime import datetime


# ====================================================================
# CONFIGURAÇÕES
# ====================================================================

arquivo_env = '/home/prange/Documentos/repos/dbt-lab/.env'

load_dotenv(arquivo_env)

webhook = os.environ.get("SLACK_WEBHOOK_URL")
db_path = os.environ.get("DB_PATH")

caminho_target = (
    '/home/prange/Documentos/repos/dbt-lab/'
    'dbt_lab/target'
)

arquivo_run_results = f'{caminho_target}/run_results.json'
arquivo_manifest = f'{caminho_target}/manifest.json'

base = 'Qualidade dos Dados | Base RH'

# Status considerados inconsistências de qualidade
STATUS_INCONSISTENCIA = ['warn', 'fail']

# Status que representam problemas de execução
STATUS_ERRO = ['error']

# Status de execução reconhecidos pelo dbt
STATUS_CONHECIDOS = [
    'pass',
    'warn',
    'fail',
    'error',
    'skipped'
]


# ====================================================================
# FUNÇÕES AUXILIARES
# ====================================================================

def gerar_barra_progresso(aprovados, inconsistencias, falhas, total):

    if total == 0:
        return ""

    segmentos = []

    for i in range(total):

        if i < aprovados:
            segmentos.append("🟩")

        elif i < aprovados + inconsistencias:
            segmentos.append("🟧")

        else:
            segmentos.append("🟥")

    return "  ".join(segmentos)


# ====================================================================
# FUNÇÃO PARA CRIAR BLOCOS DO SLACK
# ====================================================================

def adicionar_secao(texto):

    slack_blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": texto
        }
    })


def adicionar_divisor():

    slack_blocks.append({
        "type": "divider"
    })


# ====================================================================
# LEITURA DOS RESULTADOS DO DBT
# ====================================================================

with open(arquivo_run_results, 'r') as arquivo:

    run_results = json.load(arquivo)

df_status = pd.DataFrame(run_results['results'])

df_status = df_status[['unique_id', 'status']]

df_status['status'] = df_status['status'].str.lower()


# ====================================================================
# LEITURA DOS METADADOS DO MANIFEST
# ====================================================================

with open(arquivo_manifest, 'r') as arquivo:

    manifest = json.load(arquivo)

df_modelos = pd.DataFrame(manifest['nodes'].values())

df_modelos = df_modelos[
    ['unique_id', 'tags', 'meta', 'relation_name']
]

# Filtrar somente os controles da base RH
df_modelos = df_modelos[
    df_modelos['tags'].apply(
        lambda tags: 'rh' in tags
    )
].copy()


# ====================================================================
# NORMALIZAÇÃO DOS METADADOS
# ====================================================================

df_meta = pd.json_normalize(
    df_modelos['meta'].apply(
        lambda meta: meta if isinstance(meta, dict) else {}
    ),
    sep='_'
)

df_modelos = pd.concat(
    [
        df_modelos.drop(columns='meta').reset_index(drop=True),
        df_meta.reset_index(drop=True)
    ],
    axis=1
)


# ====================================================================
# CONSOLIDAÇÃO DOS RESULTADOS
# ====================================================================

df_geral = pd.merge(
    df_modelos,
    df_status,
    on='unique_id',
    how='left'
)

# Considerar somente controles que foram executados
df_controles = df_geral[
    df_geral['status'].notna()
].copy()


# ====================================================================
# CLASSIFICAÇÃO DOS RESULTADOS
# ====================================================================

qtd_total_controles = len(
    df_controles[
        df_controles['status'] != 'skipped'
    ]
)

qtd_aprovados = len(
    df_controles[
        df_controles['status'] == 'pass'
    ]
)

df_inconsistencias = df_controles[
    df_controles['status'].isin(STATUS_INCONSISTENCIA)
].copy()

qtd_problemas = len(df_inconsistencias)

qtd_falhas_execucao = len(
    df_controles[
        df_controles['status'].isin(STATUS_ERRO)
        | ~df_controles['status'].isin(STATUS_CONHECIDOS)
    ]
)

qtd_pulados = len(
    df_controles[
        df_controles['status'] == 'skipped'
    ]
)

percentual = (
    round(
        qtd_aprovados / qtd_total_controles * 100
    )
    if qtd_total_controles > 0 else 0
)


# ====================================================================
# DATA E HORA
# ====================================================================

agora = datetime.now()

data_formatada = agora.strftime(
    '%d/%m/%Y'
)

hora_formatada = agora.strftime(
    '%H:%M'
)


# ====================================================================
# PREPARAÇÃO DAS TABELAS DE AUDITORIA
# ====================================================================

detalhes_inconsistencias = []

qtd_registros_afetados = 0

qtd_falhas_relatorio = 0


with duckdb.connect(db_path) as conn:

    for indice, (_, model_info) in enumerate(
        df_inconsistencias.iterrows(),
        start=1
    ):

        audit_table = model_info['relation_name']

        sample_columns = model_info.get(
            'sample_columns',
            []
        )

        audit_title = model_info.get(
            'title',
            f'Controle {indice}'
        )

        # Garantir que sample_columns seja uma lista
        if isinstance(sample_columns, str):

            try:
                sample_columns = json.loads(sample_columns)

            except json.JSONDecodeError:
                sample_columns = [sample_columns]

        try:

            if not audit_table or not sample_columns:
                raise ValueError(
                    'Metadados da tabela de auditoria incompletos.'
                )

            # Escapar identificadores das colunas
            colunas_sql = ", ".join(
                '"' + str(coluna).replace('"', '""') + '"'
                for coluna in sample_columns
            )

            querystr = f"""
                SELECT
                    {colunas_sql}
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

            # Substituir valores nulos
            result_df = result_df.fillna("-").astype(str)

            # Preservar a apresentação original da tabela
            tabela_txt = tabulate(
                result_df,
                headers='keys',
                tablefmt='simple',
                showindex=False,
                disable_numparse=True
            )

            qtd_registros = len(result_df)

            qtd_registros_afetados += qtd_registros

            detalhes_inconsistencias.append({
                'indice': indice,
                'titulo': audit_title,
                'quantidade': qtd_registros,
                'tabela': tabela_txt
            })

        except Exception as erro:

            qtd_falhas_relatorio += 1

            detalhes_inconsistencias.append({
                'indice': indice,
                'titulo': audit_title,
                'erro': str(erro)
            })


# ====================================================================
# DEFINIÇÃO DO STATUS GERAL
# ====================================================================

if (
    qtd_total_controles == 0
    or qtd_falhas_execucao > 0
    or qtd_falhas_relatorio > 0
):

    status_geral = 'FALHA NA EXECUÇÃO'
    emoji_status = '🔴'

elif qtd_problemas > 0:

    status_geral = 'ATENÇÃO'
    emoji_status = '🟠'

else:

    status_geral = 'APROVADO'
    emoji_status = '🟢'


# ====================================================================
# BARRA DE PROGRESSO
# ====================================================================

barra_progresso = gerar_barra_progresso(
    qtd_aprovados,
    qtd_problemas,
    qtd_falhas_execucao,
    qtd_total_controles
)


# ====================================================================
# CONSTRUÇÃO DOS BLOCOS DO SLACK
# ====================================================================

slack_blocks = []


# ====================================================================
# 1. CABEÇALHO
# ====================================================================

slack_blocks.append({
    "type": "context",
    "elements": [
        {
            "type": "mrkdwn",
            "text": (
                "*MONITORAMENTO DE QUALIDADE*"
                f"   |   {emoji_status} *{status_geral}*"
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

adicionar_divisor()


# ====================================================================
# 2. INDICADORES PRINCIPAIS
# ====================================================================

adicionar_secao(
    f"{emoji_status} *{percentual}%*   "
    "*Índice de conformidade*\n"
    f"{qtd_aprovados} de {qtd_total_controles} "
    "controles aprovados\n\n"
    f"{barra_progresso}"
)


# ====================================================================
# 3. RESUMO DOS CONTROLES
# ====================================================================

slack_blocks.append({
    "type": "section",
    "fields": [
        {
            "type": "mrkdwn",
            "text": (
                f"🟩 *{qtd_aprovados}*\n"
                "Controles aprovados"
            )
        },
        {
            "type": "mrkdwn",
            "text": (
                f"🟧 *{qtd_problemas}*\n"
                "Com inconsistências"
            )
        },
        {
            "type": "mrkdwn",
            "text": (
                f"🟥 *{qtd_falhas_execucao + qtd_falhas_relatorio}*\n"
                "Falhas de execução/consulta"
            )
        },
        {
            "type": "mrkdwn",
            "text": (
                f"📋 *{qtd_registros_afetados}*\n"
                "Registros afetados"
            )
        }
    ]
})

adicionar_divisor()


# ====================================================================
# 4. RESULTADO DA VALIDAÇÃO
# ====================================================================

if status_geral == 'APROVADO':

    adicionar_secao(
        "✅ *Resultado da validação*\n"
        "Todos os testes de qualidade foram executados "
        "com sucesso. Não foram identificados registros "
        "fora dos critérios estabelecidos.\n\n"
        "🎯 *Base validada e pronta para consumo.*"
    )

elif status_geral == 'ATENÇÃO':

    adicionar_secao(
        f"⚠️ *{qtd_problemas} controles com inconsistências*\n"
        f"Foram identificados {qtd_registros_afetados} "
        "registros fora dos critérios de qualidade.\n\n"
        "Recomenda-se avaliar as ocorrências antes de "
        "considerar a base em conformidade."
    )

else:

    adicionar_secao(
        "🔴 *Falha na execução da validação*\n"
        "Foram identificados problemas durante a execução "
        "ou consulta dos controles de qualidade.\n\n"
        f"• {qtd_falhas_execucao} falhas de execução no dbt\n"
        f"• {qtd_falhas_relatorio} falhas na consulta das auditorias"
    )


# ====================================================================
# 5. DETALHAMENTO DAS INCONSISTÊNCIAS
# ====================================================================

if detalhes_inconsistencias:

    adicionar_divisor()

    adicionar_secao(
        "🔎 *DETALHAMENTO DAS OCORRÊNCIAS*"
    )

    for detalhe in detalhes_inconsistencias:

        indice = detalhe['indice']
        titulo = detalhe['titulo']

        if 'erro' in detalhe:

            adicionar_secao(
                f"🔴 *{indice:02d}. {titulo}*\n"
                f"Não foi possível consultar a tabela de auditoria.\n"
                f"`{detalhe['erro']}`"
            )

            adicionar_divisor()

            continue

        qtd_registros = detalhe['quantidade']

        tabela_txt = detalhe['tabela']

        # Título do controle
        adicionar_secao(
            f"🔴 *{indice:02d}. {titulo}*\n"
            f"_{qtd_registros} registros identificados_"
        )

        # Tabela original com tabulate
        adicionar_secao(
            f"```\n{tabela_txt}\n```"
        )

        adicionar_divisor()


# ====================================================================
# 6. CONTROLES NÃO EXECUTADOS
# ====================================================================

if qtd_pulados > 0:

    adicionar_secao(
        f"⏭️ *{qtd_pulados} controles não executados*\n"
        "Verifique se existem dependências ou condições "
        "que impediram a execução desses testes."
    )

    adicionar_divisor()


# ====================================================================
# 7. RODAPÉ
# ====================================================================

slack_blocks.append({
    "type": "context",
    "elements": [
        {
            "type": "mrkdwn",
            "text": (
                "_Relatório automático de qualidade de dados"
                " · dbt + DuckDB_"
            )
        }
    ]
})


# ====================================================================
# 8. ENVIO PARA O SLACK
# ====================================================================

payload = {
    "blocks": slack_blocks
}

if not webhook:

    print(
        "Webhook do Slack não configurado no arquivo .env"
    )

elif not db_path:

    print(
        "DB_PATH não configurado no arquivo .env"
    )

else:

    try:

        response = requests.post(
            webhook,
            json=payload,
            timeout=30
        )

        if response.status_code == 200:

            print(
                "Relatório de qualidade enviado com sucesso!"
            )

            print(
                f"Status: {status_geral}"
            )

            print(
                f"Conformidade: {percentual}%"
            )

            print(
                f"Controles: {qtd_aprovados}/{qtd_total_controles}"
            )

            print(
                f"Registros afetados: {qtd_registros_afetados}"
            )

        else:

            print(
                "Erro ao enviar para o Slack."
            )

            print(
                f"Status: {response.status_code}"
            )

            print(
                f"Resposta: {response.text}"
            )

    except requests.exceptions.RequestException as erro:

        print(
            f"Falha na comunicação com o Slack: {erro}"
        )
