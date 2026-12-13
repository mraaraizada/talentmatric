"""Verify the configured LLM provider (Gemini or Groq) and stop at plan approval without Adzuna."""

import re
from datetime import datetime, timezone
from urllib.parse import quote

from pydantic import BaseModel

from backend.gemini import GeminiCalls, ModelFailure
from backend.runner import PROVIDER_BUILDER, PROVIDER_CREDENTIAL, Settings, dependency_issues


class ProbeResult(BaseModel):
    available: bool


class JobsDisabled:
    def search(self, *args, **kwargs):
        raise AssertionError('The Gemini check must stop before calling Adzuna.')


def check_metadata(settings, model):
    import httpx

    model_id = quote(model.removeprefix('models/'), safe='')

    def fetch_gemini():
        response = httpx.get(f'https://generativelanguage.googleapis.com/v1beta/models/{model_id}',
                            headers={'x-goog-api-key': settings.api_key}, timeout=12)
        response.raise_for_status()
        if 'generateContent' not in response.json().get('supportedGenerationMethods', []):
            raise ModelFailure('The selected Gemini model does not support generateContent for this project.', 'unsupported_model')

    def fetch_groq():
        response = httpx.get(f'https://api.groq.com/openai/v1/models/{model.removeprefix("models/")}',
                            headers={'Authorization': f'Bearer {settings.api_key}'}, timeout=12)
        if response.status_code == 404:
            raise ModelFailure('The selected Groq model is not available to this API key.', 'unsupported_model')
        response.raise_for_status()

    fetch = fetch_gemini if settings.llm_provider == 'gemini' else fetch_groq
    GeminiCalls(1, provider=settings.llm_provider.capitalize(), credential_name=PROVIDER_CREDENTIAL[settings.llm_provider]) \
        .run('model metadata', fetch, model=model, attempts=1)


def check_generation(settings):
    from langchain_core.messages import HumanMessage
    from langchain_core.tools import tool
    from langgraph.checkpoint.memory import InMemorySaver

    from backend.agent import build_graph, structured
    from backend.models import Preferences

    provider_label = settings.llm_provider.capitalize()
    model = PROVIDER_BUILDER[settings.llm_provider](settings)
    calls = GeminiCalls(1, provider=provider_label, credential_name=PROVIDER_CREDENTIAL[settings.llm_provider])
    output = structured(model, ProbeResult, 'Set available to true.', {}, attempts=1, calls=calls)
    if not output.available:
        raise ModelFailure(f'{provider_label} returned an unexpected value in the structured-output check.')
    print(f'{provider_label} generation and Pydantic structured output verified.', flush=True)

    @tool
    def echo_probe(value: int) -> int:
        """Return the verification integer without any external requests."""
        return value

    reply = calls.invoke(model.bind_tools([echo_probe], tool_choice='any'),
                         [HumanMessage(content='Call echo_probe exactly once with value 7.')])
    if len(reply.tool_calls) != 1 or reply.tool_calls[0]['name'] != echo_probe.name or echo_probe.invoke(reply.tool_calls[0]['args']) != 7:
        raise ModelFailure(f'{provider_label} returned an unexpected tool call.')
    print(f'{provider_label} model-selected tool calling verified with a local tool.', flush=True)

    graph = build_graph(model, JobsDisabled(), InMemorySaver(), model_concurrency=1,
                        provider=provider_label, credential_name=PROVIDER_CREDENTIAL[settings.llm_provider])
    config = {'configurable': {'thread_id': 'provider-verification'}, 'max_concurrency': 1}
    graph.invoke({'thread_id': 'gemini-verification', 'as_of': datetime.now(timezone.utc).date().isoformat(),
                  'request': {'role': 'Data Analyst', 'location': 'Bangalore', 'preferences': ''},
                  'preferences': Preferences(require_approval=True).model_dump()}, config, interrupt_before=['draft_plan'])
    assessed = graph.get_state(config)
    if assessed.values.get('error'):
        raise ModelFailure(assessed.values['error'])
    if assessed.next != ('draft_plan',) or assessed.values.get('questions') != []:
        raise ModelFailure('Data Analyst, Bangalore did not proceed directly from assessment to planning.')
    print('Data Analyst, Bangalore passed request assessment without clarification.', flush=True)
    graph.invoke(None, config)
    snapshot = graph.get_state(config)
    if snapshot.values.get('error'):
        raise ModelFailure(snapshot.values['error'])
    if len(snapshot.interrupts) != 1 or snapshot.interrupts[0].value.get('kind') != 'plan':
        raise ModelFailure('Data Analyst, Bangalore did not reach the search-plan approval interrupt.')
    plan = snapshot.interrupts[0].value['plan']
    if not any(location.get('country') == 'in' and re.search(r'\b(?:bangalore|bengaluru)\b', location.get('location', ''), re.IGNORECASE)
               for location in plan['locations']):
        raise ModelFailure('The search plan did not identify Bangalore or Bengaluru in India.')
    print('Data Analyst, Bangalore reached plan approval. Adzuna requests: 0.', flush=True)


def main():
    settings = Settings.load()
    credential_name = PROVIDER_CREDENTIAL[settings.llm_provider]
    if not settings.api_key:
        raise SystemExit(f'Set {credential_name} before running the provider check.')
    try:
        if issues := dependency_issues():
            raise SystemExit('Install the backend requirements. ' + ', '.join(issues) + '.')
        check_metadata(settings, settings.model)
        print(f'{settings.model} is visible to this {settings.llm_provider.capitalize()} API key.', flush=True)
        if settings.fallback_model and settings.fallback_model != settings.model:
            check_metadata(settings, settings.fallback_model)
            print(f'{settings.fallback_model} is visible as a fallback.', flush=True)
        check_generation(settings)
    except ModelFailure as error:
        raise SystemExit(error.public_message) from None


if __name__ == '__main__':
    main()
