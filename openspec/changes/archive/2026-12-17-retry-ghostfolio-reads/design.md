## Decisions

Retry only the request, with waits of 1, 2 and 4 seconds. Process all HTTP responses under the existing rules. Use fixed operation names in retry warnings.

Apply the same policy to the anonymous token exchange. This POST validates a token and returns a session bearer. Keep financial POST and PUT outside the transport retry loop.

Disable the transport loop for each read in the existing correction confirmation schedule. This preserves its request count and timing. Keep explicit maintenance verification reads single-attempt.

Roll back the release by deploying the previous verified image tag.
