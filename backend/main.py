"""CrowdTrust API v1 (docs/api/openapi.yaml), the composition root: it builds the adapters, the
pipeline, the chain recorder, the service and the API (figure 4.1). Run:
uvicorn backend.main:app --reload"""

from dataclasses import replace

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
    """The one place the store is built: Firestore in the configured project and database (C.4),
    or the memory store of a laptop and the tests."""
    if settings.store == "firestore":
        from .adapters.firestore_store import FirestoreStore

        return FirestoreStore(
            project=settings.google_cloud_project or None,
            database=settings.firestore_database,
            timeout_s=settings.store_timeout_s,
        )
    return MemoryStore()


# The HMAC key of a laptop and the tests, so their pseudonyms are stable. It is in the repository,
# so it never computes a pseudonym in a deployment (4.1.8): see keys_for.
DEVELOPMENT_HMAC_KEY = "crowdtrust-development-key"


def keys_for(settings: Settings, keys: Keys) -> Keys:
    """The one place an empty HMAC key is decided. With Firestore, the deployment's store, the app
    does not start: a revision whose secret binding was dropped would otherwise write pseudonyms
    from a key anyone can read here. With the memory store it is the development key."""
    if keys.hmac_key:
        return keys
    if settings.store == "firestore":
        raise ValueError(
            "AUDIT_HMAC_KEY is empty: with CROWDTRUST_STORE=firestore the service needs the HMAC "
            "key (the secret audit-hmac-key) and does not start without it"
        )
    return replace(keys, hmac_key=DEVELOPMENT_HMAC_KEY)


def default_chain(settings: Settings, keys: Keys) -> Chain:
    """The public service is given no RPC URL and no signing key (4.1.7: those two are the
    internal service's alone), so its chain is NoChain: it still computes post_key for the
    history, under the HMAC key, and sends nothing."""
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


def admin_service(settings: Settings) -> Service:
    """The service an administrator's script runs (4.2.5, C.2: administrative operations run
    with a personal account): the store from the environment, which with CROWDTRUST_STORE=firestore
    is Firestore in GOOGLE_CLOUD_PROJECT under the administrator's own Application Default
    Credentials, so the Data Access audit logs record the writes under that account; the stub
    pipeline with the crowd module; and a recorder with no chain and no HMAC key. The scripts
    need no key: a history entry they write takes the post's pseudonym from the post's tail
    entry, and a recorder without the key refuses to compute one."""
    logs.configure(settings.log_level)
    store = default_store(settings)
    pipeline = Pipeline()
    pipeline.settings = settings
    recorder = ChainRecorder(NoChain(), store, Keys(), settings)
    return Service(settings, store, pipeline, recorder)


def create_app(
    settings: Settings | None = None,
    verifier: Verifier | None = None,
    store: Store | None = None,
    pipeline: Pipeline | None = None,
    scheduler: SchedulerVerifier | None = None,
    clock=None,
    chain: Chain | None = None,
    keys: Keys | None = None,
    sleep=None,
) -> FastAPI:
    settings = settings or Settings()
    keys = keys_for(settings, keys or Keys.from_environment())
    logs.configure(settings.log_level)
    metrics = Metrics()
    store = store or default_store(settings)
    # C.2: each service builds what its routes need. The public routes verify Firebase ID tokens
    # and delete an account at the identity provider (DELETE /me); the internal ones verify Cloud
    # Scheduler's OIDC token.
    if settings.serves_public and verifier is None:
        verifier = FirebaseVerifier(settings.firebase_project_id)
    if settings.serves_internal and scheduler is None:
        scheduler = GoogleOidcVerifier(
            settings.scheduler_audience, settings.scheduler_service_account
        )
    # The stubs need no store. The fact-check module, once it replaces its stub here, is given the
    # store as its FactCheckCache (pipeline/interfaces.py, figure 4.3's factcheck_cache).
    # Figure 4.2: the internal service needs only the fact-check side of the pipeline (the stance
    # model); the modules are stubs that load nothing yet, so both services build the same
    # pipeline until a module loads weights.
    pipeline = pipeline or Pipeline()
    # The pipeline keeps its time limits and counts its degradations with the service's own.
    pipeline.settings = settings
    pipeline.metrics = metrics
    # `sleep` is the chain jobs' pause between two asks for a receipt (time.sleep by default).
    recorder = ChainRecorder(
        chain or default_chain(settings, keys), store, keys, settings, clock, metrics, sleep
    )
    service = Service(
        settings,
        store,
        pipeline,
        recorder,
        clock,
        metrics,
        delete_identity=verifier.delete_user if verifier is not None else None,
    )
    # The limits count in the store, on the service's clock (4.1.7).
    limits = RateLimiter(store, service.now)
    return create_api(service, verifier, scheduler, settings, limits)


app = create_app()
