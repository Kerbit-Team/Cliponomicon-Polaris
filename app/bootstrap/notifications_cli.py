"""``app discord-probe``: the real Discord test of decision 43, before the notices are turned on (B-079)."""

import argparse
from uuid import UUID

from app.modules.accounts.entrypoints.cli import CommandError, ConsoleIO


def _discord_probe_command(args: argparse.Namespace, io: ConsoleIO, session_factory=None) -> int:
    import app.bootstrap.models  # noqa: F401 (registers every model)
    from app.modules.notifications.application.notices import share_url
    from app.modules.notifications.domain.ports import DiscordError
    from app.modules.notifications.wiring import build_notices, discord_config, get_discord_channel
    from app.shared.infrastructure.db.session import SessionLocal

    try:
        clip_id = UUID(args.clip_id)
    except ValueError:
        raise CommandError("the clip id is not a UUID") from None
    config = discord_config()
    if not config.public_base_url:
        raise CommandError("set «URL pública de la API» in Configuración › Discord first")
    url = share_url(config.public_base_url, clip_id)
    with (session_factory or SessionLocal)() as session:
        card = build_notices(session).clips.card(clip_id)
    print(f"Share page: {url}", file=io.stdout)
    print(
        "Card: full (title, thumbnail and video)" if card is not None
        else "Card: generic («Clip privado»): the clip is missing, not ready, or anonymous visitors may not embed it",
        file=io.stdout,
    )
    if args.dry_run:
        return 0
    # The probe ignores «Activado», so it can be run before the notices are turned on; it records no delivery.
    webhook = config.carousel_webhook_url if args.carousel else config.clip_webhook_url
    if not webhook:
        raise CommandError("that webhook is empty in Configuración › Discord")
    try:
        get_discord_channel().post(webhook, f"Prueba de Cliponomicon\n{url}")
    except DiscordError as error:
        raise CommandError(str(error)) from None
    print("Posted. Check in Discord whether the card shows the video and plays it.", file=io.stdout)
    return 0


def register_commands(subparsers) -> None:
    probe = subparsers.add_parser(
        "discord-probe",
        help="Post a test /share link of a clip to the Discord webhook.",
        description=(
            "Prints the /share page of a clip and whether its card is full, then posts it to the webhook of "
            "new clips (or of the carousel) with a test line. «Activado» is not needed; no delivery is recorded."
        ),
    )
    probe.add_argument("clip_id", help="Id of a ready clip that anonymous visitors may view and embed.")
    probe.add_argument("--carousel", action="store_true", help="Use the carousel webhook.")
    probe.add_argument("--dry-run", action="store_true", help="Only print the page and the card; post nothing.")
    probe.set_defaults(handler=_discord_probe_command)
