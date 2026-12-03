# Railway image of ContextForge: the pinned upstream image (SEC-22, same digest as compose.yaml) plus
#   - the gxg_identity plugin (ADR-0001 variant C);
#   - entrypoint.sh (variables to files) and tailscale (userspace networking, `tailscale serve`; ADR-0003).
# Build context: the repository root. The upstream image has no ENTRYPOINT and CMD ["./docker-entrypoint.sh"] in /app
# (read from the image config of this digest through the ghcr.io registry API, user 10001); the wrapper keeps that command.
ARG TAILSCALE_IMAGE=tailscale/tailscale:v1.84.2
FROM ${TAILSCALE_IMAGE} AS tailscale

FROM ghcr.io/ibm/mcp-context-forge:v1.1.2@sha256:63eaf2348f4008ba5427dd2e52da7321dcfb4f89b97ddbfef111deb8f6e41ef2
COPY gateway/contextforge/gxg_identity /app/plugins/gxg_identity
COPY deploy/railway/entrypoint.sh /opt/gxg/entrypoint.sh
COPY --from=tailscale /usr/local/bin/tailscaled /usr/local/bin/tailscale /usr/local/bin/
# Railway mounts the volume root-owned: the entrypoint starts as root, chowns it and drops to the image's user (10001).
USER root
ENV GXG_RUN_AS=10001
ENTRYPOINT ["/opt/gxg/entrypoint.sh"]
CMD ["./docker-entrypoint.sh"]
