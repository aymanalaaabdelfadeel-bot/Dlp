# Console sign-in rate limit

`POST /api/console/login` can be limited per client address. It ships **off**, because many users
behind one NAT address would share a single count and could lock each other out.

## Turn it on

One line in the console's environment:

```
RATE_LIMIT_CONSOLE_LOGIN=20
```

This allows 20 sign-in attempts per address in each window (default 300 seconds, set with
`RATE_LIMIT_CONSOLE_LOGIN_WINDOW`). The next attempt gets HTTP 429 and an audit entry with outcome
`rate_limited`. `0` or unset means off. It sits on top of the per-account lockout (5 wrong passwords
or wrong two-factor codes in 15 minutes).

## Behind the bundled reverse proxy

Every request then arrives from the proxy, so without more setup all users share the proxy's address.
To count the real client, set both:

```
TRUST_PROXY_HEADERS=1
TRUSTED_PROXIES=172.18.0.0/16
```

`TRUSTED_PROXIES` is a comma-separated list of IPs or CIDRs of the proxies in front of the console.
`X-Forwarded-For` is believed only when the request itself came from one of them, and it is read from
the right: the first address that is not a trusted proxy is the client. Addresses a visitor writes at
the left of the header are ignored. With `TRUST_PROXY_HEADERS=1` and no `TRUSTED_PROXIES`, the header
is not believed at all. The same address logic serves the enrollment and Sophos limits.
