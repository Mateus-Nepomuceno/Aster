"""Motor PWM segregado, curvas de segurança térmica, daemon `asterd` e cliente socket."""

from .cliente import ClienteControleSocket
from .curva import AvaliadorCanalCurva, DecisaoTermica, MotorCurvaTermica, interpolar_curva
from .daemon import (
    GRUPOS_AUTORIZADOS_PADRAO,
    ControladorVentoinhas,
    ServidorSocketAsterd,
    ServidorSocketNitrofind,
    verificar_peer_autorizado,
)
from .hw_pwm import (
    ARQUIVOS_PWM_AUTORIZADOS,
    PWM_ENABLE_AUTO,
    PWM_ENABLE_MANUAL,
    PWM_ENABLE_MAX,
    ControladorPwmAcer,
    EstadoBrutoPwm,
    ResultadoEscritaPwm,
    percentual_para_pwm,
    pwm_para_percentual,
)
from .perfil_termico import ControladorPerfilTermicoAcer

__all__ = [
    "ARQUIVOS_PWM_AUTORIZADOS",
    "AvaliadorCanalCurva",
    "ClienteControleSocket",
    "ControladorPwmAcer",
    "ControladorPerfilTermicoAcer",
    "ControladorVentoinhas",
    "DecisaoTermica",
    "EstadoBrutoPwm",
    "GRUPOS_AUTORIZADOS_PADRAO",
    "MotorCurvaTermica",
    "PWM_ENABLE_AUTO",
    "PWM_ENABLE_MANUAL",
    "PWM_ENABLE_MAX",
    "ResultadoEscritaPwm",
    "ServidorSocketAsterd",
    "ServidorSocketNitrofind",
    "interpolar_curva",
    "percentual_para_pwm",
    "pwm_para_percentual",
    "verificar_peer_autorizado",
]
