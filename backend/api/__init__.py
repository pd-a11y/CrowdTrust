"""Layer 2 of figure 4.1, the API layer: the only place with HTTP. The routes, the Error model, the
identity of the caller and the rate limits. It may import the service layer and every layer below
it (pipeline, adapters) and the shared modules (settings, logs, metrics, times, rounding)."""
