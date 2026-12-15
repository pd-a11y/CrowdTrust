"""«adapter» Keys (figure 4.4): the three keys of 4.1.4.10, read once at start-up.

On Cloud Run the platform reads them from Secret Manager when a revision starts and hands them to
the process as these environment variables (infra/config.py, 4.1.9). A service is given only the
keys it needs (4.1.7.4): the public one the fact-check key, the internal one all three. So a field
may be empty: no RPC URL means no chain. A service given none of them still starts: no key stands
behind a post's pseudonym, which is random and kept in the post document (4.1.8.5).

No key is ever in a repr, so none reaches a log line through this record.
"""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Keys:
    # UC-10: the recorder's wallet on Sepolia, and the JSON-RPC endpoint that reaches it.
    signing_key: str = field(default="", repr=False)
    rpc_url: str = field(default="", repr=False)
    # F4: the Google Fact Check Tools API.
    fact_check_api_key: str = field(default="", repr=False)

    @classmethod
    def from_environment(cls) -> "Keys":
        """Each value without white space at either end. Secret Manager keeps the bytes it was
        given, so a value added with a line end (Python's print, PowerShell's pipe) would
        otherwise reach the service with it: a signing key, an RPC URL or a fact-check key that
        does not work."""

        def read(name: str) -> str:
            return os.environ.get(name, "").strip()

        return cls(
            signing_key=read("CHAIN_PRIVATE_KEY"),
            rpc_url=read("CHAIN_RPC_URL"),
            fact_check_api_key=read("FACTCHECK_API_KEY"),
        )
