"""«adapter» Keys (figure 4.4): the four keys of 4.1.7, read once at start-up.

On Cloud Run the platform reads them from Secret Manager when a revision starts and hands them to
the process as these environment variables (infra/config.py). A service is given only the keys it
needs, so a field may be empty: no HMAC key means a development key, so a laptop still gets stable
pseudonyms; no RPC URL means no chain.
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Keys:
    # 4.1.8: the key behind every post's pseudonym, post_key = HMAC-SHA256(key, post_id ‖ k_post).
    hmac_key: str = ""
    # UC-10: the recorder's wallet on Sepolia, and the JSON-RPC endpoint that reaches it.
    signing_key: str = ""
    rpc_url: str = ""
    # F4: the Google Fact Check Tools API.
    fact_check_api_key: str = ""

    @classmethod
    def from_environment(cls) -> "Keys":
        return cls(
            hmac_key=os.environ.get("AUDIT_HMAC_KEY", ""),
            signing_key=os.environ.get("CHAIN_PRIVATE_KEY", ""),
            rpc_url=os.environ.get("CHAIN_RPC_URL", ""),
            fact_check_api_key=os.environ.get("FACTCHECK_API_KEY", ""),
        )
