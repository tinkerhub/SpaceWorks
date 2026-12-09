from rest_framework.exceptions import APIException


class RetiredMachineMaintenance(Exception):
    pass


class InactiveMaintenanceSchedule(Exception):
    pass


class MaintenanceStatusConflict(Exception):
    pass


class StaleMaintenanceOccurrence(APIException):
    status_code = 409
    default_detail = "The maintenance occurrence changed. Reload the schedule."
    default_code = "maintenance_occurrence_stale"
