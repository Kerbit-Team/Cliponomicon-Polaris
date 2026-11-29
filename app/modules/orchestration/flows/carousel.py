"""Every local midnight, the carousel of the day is chosen (B-078, decision 37)."""

from app.modules.discovery.public import SelectDailyCarousel
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.schedules import MissedRun, ScheduleDefinition

CAROUSEL_DAILY = FlowDefinition(
    name="discovery.carousel.daily",
    steps=(StepDefinition("select", lambda context, attempt: SelectDailyCarousel()),),
)

CAROUSEL_DAILY_SCHEDULE = ScheduleDefinition(
    name="discovery.carousel.daily",
    title="Selección del carrusel del día",
    flow=CAROUSEL_DAILY.name,
    cron="0 0 * * *",  # read in the zone of Configuración › Orquestación (Europe/Madrid by default)
    missed=MissedRun.RUN_ON_START,
)
