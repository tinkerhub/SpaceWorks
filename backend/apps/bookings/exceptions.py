from rest_framework.exceptions import APIException


class BookingConflict(Exception):
    pass


class PendingBookingAnswersConflict(APIException):
    status_code = 409
    default_code = "pending_booking_answers_conflict"
    default_detail = "You already requested this slot with different answers. Contact staff to update your request."

    def __init__(self):
        self.detail = {"detail": self.default_detail, "code": self.default_code}


class BookingInvalidTransition(Exception):
    pass


class BookerNamesRequiresAvailability(APIException):
    status_code = 400
    default_code = 'booker_names_requires_availability'
    default_detail = 'Booker names require public availability to be enabled.'

    def __init__(self):
        self.detail = {
            'detail': self.default_detail,
            'code': self.default_code,
        }
