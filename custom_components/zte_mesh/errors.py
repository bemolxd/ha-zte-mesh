class ZteError(Exception):
    pass


class ZteAuthError(ZteError):
    pass


class ZteBusyError(ZteError):
    pass


class ZteInUse(ZteBusyError):
    pass


class ZteSessionExpired(ZteError):
    pass


class ZteUnsupported(ZteError):
    pass


class ZteCertificateError(ZteError):
    pass


class ZteInsecure(ZteError):
    pass
