"""CrowdTrust API v1 (docs/api/openapi.yaml), the composition root: it builds the adapters, the
pipeline, the chain recorder, the service and the API (figure 4.1). Run:
uvicorn backend.main:app --reload"""

from fastapi import FastAPI

from . import logs
from .adapters.chain import Chain, NoChain
from .adapters.keys import Keys
from .adapters.memory_store import MemoryStore
from .adapters.store import Store
from .api.rate_limiter import RateLimiter
from .api.routes import create_api
from .api.verifier import FirebaseVerifier, GoogleOidcVerifier, SchedulerVerifier, Verifier
from .metrics import Metrics
from .pipeline.chain_recorder import ChainRecorder
from .pipeline.pipeline import Pipeline
from .service.service import Service
from .settings import Settings


def default_store(settings: Settings) -> Store:
    if settings.store == "firestore":
        from .adapters.firestore_store import FirestoreStore

        return FirestoreStore(project=settings.google_cloud_project or None)
    return MemoryStore()


def default_chain(settings: Settings, keys: Keys) -> Chain:
    if keys.rpc_url:
        from .adapters.ethereum import EthereumChain

        return EthereumChain(
            keys.rpc_url,
            settings.chain_id,
            settings.chain_contract_address,
            keys.signing_key,
            settings.chain_timeout_s,
        )
    return NoChain()


def create_app(
    settings: Settings | None = None,
    verifier: Verifier | None = None,
    store: Store | None = None,
    pipeline: Pipeline | None = None,
    scheduler: SchedulerVerifier | None = None,
    clock=None,
    chain: Chain | None = None,
    keys: Keys | None = None,
) -> FastAPI:
    settings = settings or Settings()
    keys = keys or Keys.from_environment()
    logs.configure(settings.log_level)
    metrics = Metrics()
    store = store or default_store(settings)
    verifier = verifier or FirebaseVerifier(settings.firebase_project_id)
    scheduler = scheduler or GoogleOidcVerifier(
        settings.scheduler_audience, settings.scheduler_service_account
    )
    # The stubs need no store. The fact-check module, once it replaces its stub here, is given the
    # store as its FactCheckCache (pipeline/interfaces.py, figure 4.3's factcheck_cache).
    pipeline = pipeline or Pipeline()
    # The pipeline keeps its time limits and counts its degradations with the service's own.
    pipeline.settings = settings
    pipeline.metrics = metrics
    recorder = ChainRecorder(
        chain or default_chain(settings, keys), store, keys, settings, clock, metrics
    )
    service = Service(
        settings,
        store,
        pipeline,
        recorder,
        clock,
        metrics,
        delete_identity=verifier.delete_user,
    )
    # The limits count in the store, on the service's clock (4.1.7).
    limits = RateLimiter(store, service.now)
    return create_api(service, verifier, scheduler, settings, limits)


app = create_app()
