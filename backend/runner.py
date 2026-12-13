import importlib.util
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from threading import Lock

from .gemini import DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL, build_gemini_model, build_groq_model
from .models import MarketBrief
from .storage import RunStore
from .usage import RequestLedger, RequestLimits


RESEARCH_IMPORTS = (
    ('langgraph.graph', ('StateGraph', 'START', 'END')),
    ('langgraph.types', ('Command', 'Send', 'interrupt')),
    ('langgraph.checkpoint.sqlite', ('SqliteSaver',)),
    ('langgraph.store.sqlite', ('SqliteStore',)),
    ('langchain_core.messages', ('HumanMessage', 'SystemMessage')),
    ('langchain_core.tools', ('tool',)),
    ('langchain_google_genai', ('ChatGoogleGenerativeAI',)),
    ('langchain_groq', ('ChatGroq',)),
    ('httpx', ('Client', 'Timeout')),
)

PROVIDER_CREDENTIAL = {'gemini': 'GOOGLE_API_KEY', 'groq': 'GROQ_API_KEY'}
PROVIDER_DEFAULT_MODEL = {'gemini': DEFAULT_GEMINI_MODEL, 'groq': DEFAULT_GROQ_MODEL}
PROVIDER_BUILDER = {'gemini': build_gemini_model, 'groq': build_groq_model}


def dependency_issues():
    issues = []
    for module_name, symbols in RESEARCH_IMPORTS:
        try:
            module = import_module(module_name)
        except ModuleNotFoundError as error:
            missing = error.name or module_name
            issue = f'{missing} missing'
        except (ImportError, OSError) as error:
            issue = f'{module_name} could not load ({type(error).__name__})'
        else:
            absent = [f'{module_name}.{symbol}' for symbol in symbols if not hasattr(module, symbol)]
            if not absent:
                continue
            issue = f'{", ".join(absent)} unavailable in the installed version'
        if issue not in issues:
            issues.append(issue)
    return issues


def environment():
    if importlib.util.find_spec('dotenv'):
        from dotenv import dotenv_values
        return {**dotenv_values('.env'), **os.environ}
    # The unconfigured preview can still read simple KEY=value settings.
    local = Path('.env')
    values = {}
    if local.is_file():
        for line in local.read_text(encoding='utf-8-sig').splitlines():
            name, separator, value = line.partition('=')
            if separator and name.strip().isidentifier():
                values[name.strip()] = value.strip().strip('\'"')
    return {**values, **os.environ}


def integer_setting(values, name, default, minimum=0, maximum=10_000):
    try:
        value = int(values[name]) if values.get(name) else default
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be an integer.') from None
    if not minimum <= value <= maximum:
        raise ValueError(f'{name} must be between {minimum} and {maximum}.')
    return value


@dataclass
class Settings:
    data_dir: Path
    api_key: str = field(default='', repr=False)
    model: str = DEFAULT_GEMINI_MODEL
    fallback_model: str = ''
    adzuna_id: str = ''
    adzuna_key: str = field(default='', repr=False)
    origin: str = ''
    llm_provider: str = 'gemini'
    llm_max_concurrency: int = 2
    llm_timeout_seconds: int = 60
    adzuna_limits: RequestLimits = field(default_factory=RequestLimits)
    adzuna_cache_seconds: int = 0

    @classmethod
    def load(cls):
        values = environment()
        provider = (values.get('LLM_PROVIDER') or 'gemini').strip().lower()
        if provider not in PROVIDER_CREDENTIAL:
            raise ValueError(f'Set LLM_PROVIDER to one of: {", ".join(PROVIDER_CREDENTIAL)}.')
        credential_name = PROVIDER_CREDENTIAL[provider]
        api_key = (values.get(credential_name) or (values.get('GEMINI_API_KEY') if provider == 'gemini' else None) or '').strip()
        limits = RequestLimits(
            total=integer_setting(values, 'ADZUNA_MAX_CALLS', 25, minimum=1),
            elsewhere=integer_setting(values, 'ADZUNA_CALLS_USED_ELSEWHERE', 0),
            reserve=integer_setting(values, 'ADZUNA_INTERVIEW_RESERVE', 8),
            per_run=integer_setting(values, 'ADZUNA_MAX_CALLS_PER_RUN', 5, minimum=1, maximum=36),
            interview=(values.get('ADZUNA_INTERVIEW_MODE') or '').strip() == '1',
        )
        return cls(data_dir=Path(values.get('TALENTMETRIC_DATA_DIR') or '.talentmetric'),
                   api_key=api_key, model=(values.get('LLM_MODEL') or values.get('TALENTMETRIC_MODEL') or PROVIDER_DEFAULT_MODEL[provider]).strip(),
                   fallback_model=(values.get('LLM_FALLBACK_MODEL') or '').strip(),
                   adzuna_id=(values.get('ADZUNA_APP_ID') or '').strip(), adzuna_key=(values.get('ADZUNA_APP_KEY') or '').strip(),
                   origin=(values.get('TALENTMETRIC_PUBLIC_ORIGIN') or '').rstrip('/'), llm_provider=provider,
                   llm_max_concurrency=integer_setting(values, 'LLM_MAX_CONCURRENCY', 2, minimum=1, maximum=4),
                   llm_timeout_seconds=integer_setting(values, 'LLM_TIMEOUT_SECONDS', 60, minimum=10, maximum=120),
                   adzuna_limits=limits, adzuna_cache_seconds=integer_setting(values, 'ADZUNA_CACHE_SECONDS', 0, maximum=900))

    def blockers(self):
        credential_name = PROVIDER_CREDENTIAL[self.llm_provider]
        names = {credential_name: self.api_key, 'ADZUNA_APP_ID': self.adzuna_id, 'ADZUNA_APP_KEY': self.adzuna_key}
        missing = [key for key, value in names.items() if not value.strip()]
        packages = dependency_issues()
        blockers = []
        if missing:
            blockers.append(f'Missing credentials: {", ".join(missing)}.')
        if packages:
            blockers.append(f'Install the backend dependencies from requirements.txt in the Python environment running this server, then restart. {", ".join(packages)}.')
        return blockers


class ResearchRunner:
    def __init__(self, settings, graph=None):
        self.settings = settings
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.store = RunStore(settings.data_dir / 'workspace.sqlite3')
        self.ledger = RequestLedger(settings.data_dir / 'adzuna-usage.sqlite3', settings.adzuna_id,
                                    settings.adzuna_limits, settings.adzuna_cache_seconds)
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='research')
        self.lock = Lock()
        self.graph = graph
        self.checkpoint_connection = None
        self.jobs = None
        if not self.blockers():
            for identity in self.store.interrupted_runs():
                self.enqueue(identity)

    def blockers(self):
        if self.graph is not None:
            return []
        blockers = self.settings.blockers()
        if self.store.preference_store is None and not blockers:
            blockers.append('Restart TalentMetric to initialize the installed LangGraph SQLite preferences store.')
        return blockers

    def load_graph(self):
        with self.lock:
            if self.graph is None:
                from langgraph.checkpoint.sqlite import SqliteSaver
                from .agent import build_graph
                from .sources import Adzuna

                build_model = PROVIDER_BUILDER[self.settings.llm_provider]
                model = build_model(self.settings)
                fallback = self.settings.fallback_model
                fallback_model = build_model(self.settings, model=fallback) if fallback and fallback != self.settings.model else None
                self.checkpoint_connection = sqlite3.connect(self.settings.data_dir / 'checkpoints.sqlite3',
                                                             check_same_thread=False, timeout=15)
                self.jobs = Adzuna(self.settings.adzuna_id, self.settings.adzuna_key, ledger=self.ledger)
                self.graph = build_graph(model, self.jobs, SqliteSaver(self.checkpoint_connection), self.store.preference_store,
                                         model_concurrency=self.settings.llm_max_concurrency, fallback_model=fallback_model,
                                         provider=self.settings.llm_provider.capitalize(),
                                         credential_name=PROVIDER_CREDENTIAL[self.settings.llm_provider])
        return self.graph

    def enqueue(self, identity):
        self.pool.submit(self.execute, identity)

    def execute(self, identity):
        run = self.store.claim(identity)
        if run is None:
            return
        try:
            from langgraph.types import Command

            graph = self.load_graph()
            config = {'configurable': {'thread_id': identity}, 'max_concurrency': self.settings.llm_max_concurrency, 'recursion_limit': 35}
            snapshot = graph.get_state(config)
            pending = snapshot.interrupts
            resume = run['resume']
            initial = None
            if resume and 'retry_node' in resume and snapshot.values.get('model_retry_count', 0) < resume['retry_count']:
                node = resume['retry_node']
                if node in ('assess', 'draft_plan'):
                    invalid = not snapshot.values.get('error') or pending or snapshot.values.get('attempts') or snapshot.values.get('report')
                elif node == 'reassess':
                    invalid = pending or not snapshot.values.get('report') or not snapshot.values.get('postings')
                else:
                    invalid = True
                if invalid:
                    self.store.finish(identity, 'failed', error='The saved run is no longer eligible for a model retry.')
                    return
                preferences = {**snapshot.values['preferences'], 'require_approval': True}
                update = {'error': None, 'model_retry': None, 'model_retry_count': resume['retry_count'], 'preferences': preferences}
                if node == 'reassess':
                    update['reassess_rounds'] = 0
                initial = Command(goto=node, update=update)
            elif not snapshot.values and not resume:
                initial = {'thread_id': identity, 'as_of': run['created_at'][:10], 'request': run['request'],
                           'preferences': run['preferences']}
            elif pending and resume and pending[0].id == resume.get('interrupt_id'):
                initial = Command(resume={pending[0].id: resume['response']})

            if initial is not None or snapshot.next and not pending:
                stages = {'assess': 'assess', 'clarify': 'clarification', 'draft_plan': 'draft_plan', 'approve': 'plan',
                          'search': 'search', 'analyse_batch': 'analyse_batch', 'assess_coverage': 'assess_coverage',
                          'reassess': 'analyse_batch', 'broaden': 'broaden', 'brief': 'brief'}
                stage = run['stage']
                counts = {'attempts': run['attempts'], 'retrieved': run['retrieved'], 'assessed': run['assessed']}
                if resume or snapshot.values:
                    stage = 'resuming'
                    self.store.progress(identity, stage, **counts)
                for mode, chunk in graph.stream(initial, config, stream_mode=['tasks', 'updates'], durability='sync'):
                    if mode == 'tasks':
                        if 'input' in chunk and chunk.get('name') in stages:
                            started = stages[chunk['name']]
                            if started != stage:
                                stage = started
                                self.store.progress(identity, stage, **counts)
                        continue
                    for node, update in chunk.items():
                        if node == 'search':
                            counts['attempts'] = len(update['attempts'])
                            counts['retrieved'] = sum(item['raw_count'] for item in update['attempts'])
                        elif node == 'analyse_batch':
                            counts['assessed'] += sum(len(item['assessed_ids']) for item in update['batches'])
                        else:
                            continue
                        self.store.progress(identity, stage, **counts)
                snapshot = graph.get_state(config)

            values = snapshot.values
            attempts = values.get('attempts', [])
            assessed = {key for batch in values.get('batches', []) for key in batch['assessed_ids']}
            self.store.progress(identity, self.store.get(identity)['stage'], attempts=len(attempts),
                                retrieved=sum(attempt['raw_count'] for attempt in attempts), assessed=len(assessed))
            if snapshot.interrupts:
                waiting = snapshot.interrupts[0]
                self.store.finish(identity, 'waiting', pending={'id': waiting.id, **waiting.value})
            elif values.get('report'):
                report = MarketBrief.model_validate(values['report'])
                self.store.finish(identity, report.status, report=report.model_dump(mode='json'))
            else:
                self.store.finish(identity, 'failed', pending=values.get('model_retry'),
                                  error=values.get('error') or 'The agent ended before a report was available.')
        except Exception as error:
            # Exceptions from providers can contain credential-bearing URLs. Store only a safe message.
            print(f'Research {identity} stopped: {type(error).__name__}', flush=True)
            self.store.finish(identity, 'failed', error='Research stopped unexpectedly. Check backend dependencies and provider configuration before starting another run.')

    def close(self):
        self.pool.shutdown(wait=True)
        if self.jobs:
            self.jobs.client.close()
        if self.checkpoint_connection:
            self.checkpoint_connection.close()
        self.store.close()
