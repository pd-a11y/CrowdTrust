"""«adapter» Keys (figure 4.4): the four keys of 4.1.7, read once at start-up.

On Cloud Run the platform reads them from Secret Manager when a revision starts and hands them to
the process as these environment variables (infra/config.py, 4.1.9). A service is given only the
keys it needs (4.1.7): the public one the HMAC key and the fact-check key, the internal one all
four. So a field may be empty: no RPC URL means no chain. An empty HMAC key is decided by the
composition root (main.keys_for): a refusal to start with Firestore, the development key with the
memory store.

No key is ever in a repr, so none reaches a log line through this record.
"""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Keys:
    # 4.1.8: the key behind the pseudonym a post takes at its first history entry and keeps for
    # its life, post_key = HMAC-SHA256(key, post_id ‖ k_post).
    hmac_key: str = field(default="", repr=False)
    # UC-10: the recorder's wallet on Sepolia, and the JSON-RPC endpoint that reaches it.
    signing_key: str = field(default="", repr=False)
    rpc_url: str = field(default="", repr=False)
    # F4: the Google Fact Check Tools API.
    fact_check_api_key: str = field(default="", repr=False)

    @classmethod
    def from_environment(cls) -> "Keys":
        """Each value without white space at either end. Secret Manager keeps the bytes it was
        given, so a value added with a line end (Python's print, PowerShell's pipe) would
        otherwise reach the service with it: a different HMAC key than the one written down, a
        signing key or an RPC URL that does not work."""

        def read(name: str) -> str:
            return os.environ.get(name, "").strip()

        return cls(
            hmac_key=read("AUDIT_HMAC_KEY"),
            signing_key=read("CHAIN_PRIVATE_KEY"),
            rpc_url=read("CHAIN_RPC_URL"),
            fact_check_api_key=read("FACTCHECK_API_KEY"),
        )
