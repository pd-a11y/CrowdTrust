"""CrowdTrust API v1 (docs/api/openapi.yaml), the composition root: it builds the adapters, the
pipeline, the chain recorder, the service and the API (figure 4.1). Run:
uvicorn backend.main:app --reload"""

import json
import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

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
from .pipeline.interfaces import (
    AuthorRecord,
    FactCheckCache,
    FactChecks,
    MachineResult,
    MachineScorer,
    ReadPost,
    WordExplanation,
)
from .pipeline.pipeline import Pipeline
from .pipeline.stubs import StubFactChecks, StubMachine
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


# ml/ sits beside backend/, in a checkout and in the image (/app). CD downloads the files of the
# manifest under ml/artifacts, each under its version's folder (.github/scripts/fetch_models.py).
ML = Path(__file__).resolve().parents[1] / "ml"
MODEL_MANIFEST = ML / "MODEL_MANIFEST.json"
MODEL_ARTIFACTS = ML / "artifacts"
# The version of an image built without a manifest: the stand-in scorer (Settings.model_version).
STAND_IN_MODEL = "stub-0"


class NoContentModel:
    """The machine score of the internal service, which loads no content model (4.1.9, figure
    4.2): its routes never score or explain a post. A call would be a mistake in the wiring, so
    it fails, rather than store the stand-in's score under the real model's version."""

    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult:
        raise RuntimeError("the internal service loads no content model (4.1.9)")

    def explain_words(
        self, text: str, before_batch: Callable[[], None] | None = None
    ) -> WordExplanation:
        raise RuntimeError("the internal service loads no content model (4.1.9)")


def model_release(version: str, manifest_path: Path = MODEL_MANIFEST) -> float:
    """The reference content score C0 of the model `version` (B.10: computed once for each model
    version and written into the manifest), from the manifest the image was built with; a
    manifest of another version, or without a C0 between 0 and 100, stops the start."""
    if not manifest_path.exists():
        raise ValueError(f"MODEL_VERSION is {version!r}, but there is no {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("version") != version:
        raise ValueError(
            f"MODEL_VERSION is {version!r}, but {manifest_path.name} is the release of "
            f"{manifest.get('version')!r}"
        )
    c0 = manifest.get("reference_content_score")
    if isinstance(c0, bool) or not isinstance(c0, int | float) or not 0 < c0 < 100:
        raise ValueError(
            f"{manifest_path.name}: reference_content_score is {c0!r}, not C0 between 0 and 100"
        )
    return float(c0)


def default_machine(
    settings: Settings, manifest_path: Path = MODEL_MANIFEST, artifacts: Path = MODEL_ARTIFACTS
) -> MachineScorer:
    """The one place the machine score is built (4.1.9: a model is released with the image).

    An image built without ml/MODEL_MANIFEST.json runs the stand-in scorer. Otherwise the public
    service loads the Machine Score Lead's QTrustScorer (ml/scorer.py, docs/setup/model.md) here,
    once, while the app is built: from the files of its version under ml/artifacts/<version>/,
    with the C0 of the manifest. Uvicorn takes no request before the app is built, so an
    instance answers its startup probe only once the model is loaded (4.1.9). The internal
    service loads no content model.
    """
    version = settings.model_version
    if version == STAND_IN_MODEL:
        return StubMachine()
    if not settings.serves_public:
        return NoContentModel()
    c0 = model_release(version, manifest_path)
    from ml.scorer import QTrustScorer  # TensorFlow is imported here, by the public service only

    return QTrustScorer(artifacts / version, model_version=version, reference_content_score=c0)


# 4.2.3: the share of the time limit N given to the fact-check request's waits, to connect and for
# each read, so that an answer that stalls fails before N. It is a limit on each wait, not on the
# whole request: the pipeline's budget N is what bounds the lookup, the cache's read and write
# included.
FACT_CHECK_SHARE = 0.75


def default_fact_checks(
    settings: Settings, keys: Keys, cache: FactCheckCache
) -> tuple[FactChecks, FactChecks | None]:
    """The one place the fact-check lookup is built (F4, B.10): a first check's and a recheck's.

    With the key the service is given (both services read factcheck-api-key, 4.1.7), it is the
    fact-check module's GoogleFactChecks (factcheck/fact_check.py), with the store as its cache
    (figure 4.3, factcheck_cache), and a recheck's asks the API without reading the cache (UC-09,
    table 4.9). Without the key it is the stub, which finds nothing: a laptop and the tests. A
    deployment without it is a revision whose secret binding was dropped, and its posts would read
    "no fact-check found", so the start says so in the log.

    A byte order mark that an editor on Windows put before the key is dropped, with the white
    space around it (usable_key). A key that is then not printable ASCII cannot be the API key:
    every lookup fails, as when the API does not answer, so the posts are not searched and the
    failures are counted (table 4.9), and the start says so, without the key.
    """
    from factcheck.fact_check import GoogleFactChecks, UnusableKey, usable_key

    try:
        key = usable_key(keys.fact_check_api_key)
    except ValueError as error:
        logging.getLogger(logs.LOGGER).warning(
            "FACTCHECK_API_KEY %s: every fact-check search fails until a revision is given a "
            "corrected version of the secret factcheck-api-key",
            error,
        )
        return UnusableKey(), None
    if not key:
        if settings.store == "firestore":
            logging.getLogger(logs.LOGGER).warning(
                "FACTCHECK_API_KEY is empty: no fact-check is searched until a revision is given "
                "the secret factcheck-api-key"
            )
        return StubFactChecks(), None

    timeout_s = FACT_CHECK_SHARE * settings.external_timeout_s
    return (
        GoogleFactChecks(key, cache, timeout_s=timeout_s),
        GoogleFactChecks(key, cache, read_cache=False, timeout_s=timeout_s),
    )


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
    # The fact-check lookup is given the store as its FactCheckCache (pipeline/interfaces.py,
    # figure 4.3's factcheck_cache); the other stubs need no store.
    # Figure 4.2, 4.1.9: the internal service needs only the fact-check side of the pipeline (the
    # stance model), so only the public service loads the content model (default_machine).
    if pipeline is None:
        fact_checks, rechecks = default_fact_checks(settings, keys, store)
        pipeline = Pipeline(
            fact_checks=fact_checks, rechecks=rechecks, machine=default_machine(settings)
        )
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
