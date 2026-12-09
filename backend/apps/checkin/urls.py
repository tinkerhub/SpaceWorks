from django.urls import path

from apps.checkin.history_views import CheckinHistoryView
from apps.checkin.views import CheckinLookupView

app_name = "checkin"

urlpatterns = [
    path(
        "public/<slug:makerspace_slug>/checkin/lookup",
        CheckinLookupView.as_view(),
        name="lookup",
    ),
    path(
        "public/<slug:makerspace_slug>/checkin/history",
        CheckinHistoryView.as_view(),
        name="history",
    ),
]
