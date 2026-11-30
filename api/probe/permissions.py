from rest_framework import permissions
from tculink.utils.permissions import check_permission
from tculink.coordinators import CommonPermissions

class HasProbeAccess(permissions.BasePermission):
    # for view permission
    def has_permission(self, request, view):
        return request.user and request.user.is_authenticated

    # for object level permissions
    def has_object_permission(self, request, view, car_obj):
        _, _, allowed = check_permission(car_obj.car, request.user, CommonPermissions.READ_PROBE)
        return allowed