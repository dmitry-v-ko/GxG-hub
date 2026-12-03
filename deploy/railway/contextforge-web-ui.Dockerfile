# Railway image of the ContextForge web UI (GL-6; replaces the built-in admin UI, end of support 2027-01-27): the pinned
# upstream image (React SPA + Fastify BFF; 0.3.2 targets the gateway API v1.1.2) plus entrypoint.sh and tailscale
# (userspace networking, `tailscale serve`; ADR-0003), as in contextforge.Dockerfile.
# Upstream: USER 1001, WORKDIR /opt/app-root/src, ENTRYPOINT container-entrypoint (s2i: exec "$@"), CMD node dist/index.js;
# the UBI9 base has sh and setpriv (layers of this digest read through the ghcr.io registry API, 2026-12-03).
ARG TAILSCALE_IMAGE=tailscale/tailscale:v1.84.2
FROM ${TAILSCALE_IMAGE} AS tailscale

FROM ghcr.io/contextforge-org/contextforge-web-ui:0.3.2@sha256:1710facdd8394c26dda1e726d3d4898e178c0ae8305ed3623233718139ad31b1
COPY deploy/railway/entrypoint.sh /opt/gxg/entrypoint.sh
COPY --from=tailscale /usr/local/bin/tailscaled /usr/local/bin/tailscale /usr/local/bin/
# Railway mounts the volume root-owned: the entrypoint starts as root, chowns it and drops to the image's user (1001).
USER root
ENV GXG_RUN_AS=1001
ENTRYPOINT ["/opt/gxg/entrypoint.sh"]
CMD ["node", "dist/index.js"]
