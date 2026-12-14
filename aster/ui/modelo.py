"""Lógica pura de apresentação e formatação do painel Aster (sem dependência de GTK).

Permite validar todos os estados, textos em português brasileiro, distinção de
origem (real vs. simulado), sensores indisponíveis e conflitos de perfil mesmo
em ambientes sem servidor gráfico.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone

from aster.contrato import (
    EstadoBateria,
    EstadoEnergiaSistema,
    EstadoPerfilTermico,
    EstadoRecursosOpcionais,
    IdentificacaoEquipamento,
    LeituraSensor,
    LeituraVentoinha,
    SnapshotSistema,
    formatar_rpm_pt,
    formatar_temperatura_pt,
    rotulo_perfil_energia,
    rotulo_perfil_termico,
)

TEXTO_SOMENTE_LEITURA = "Somente leitura • Controle automático do firmware"
TEXTO_RECURSO_AUSENTE_CICLO_1 = "Não detectado / sem controle ativo no Ciclo 1"
TEXTO_NOTA_SEM_ESCRITA = (
    "Nenhum controle físico está habilitado no Ciclo 1. "
    "O firmware mantém o controle automático de perfis e ventoinhas."
)

ROTULOS_MODO_VENTOINHA: dict[str, str] = {
    "auto": "Automático (firmware)",
    "max": "Máximo (firmware)",
    "custom": "Personalizado",
}

ROTULOS_DGPU: dict[str, str] = {
    "active": "Ativa",
    "suspended": "Suspensa (economia de energia)",
}


@dataclass(frozen=True)
class ItemSensorUI:
    chave: str
    rotulo: str
    valor_texto: str
    detalhe: str
    badge_texto: str | None
    disponivel: bool
    nivel_alerta: str  # "normal" | "atencao" | "critico" | "indisponivel"
    rotulo_acessivel: str
    temperatura_c: float | None = None


@dataclass(frozen=True)
class ItemVentoinhaUI:
    chave: str
    rotulo: str
    rpm_texto: str
    modo_texto: str
    detalhe: str
    disponivel: bool
    parada_valida: bool
    rotulo_acessivel: str


@dataclass(frozen=True)
class EstadoPerfisUI:
    acer_ativo: str
    acer_fonte: str
    acer_opcoes_texto: str
    acer_opcoes: tuple[str, ...]
    acer_disponivel: bool
    acer_motivo: str | None
    sistema_ativo: str
    sistema_servico: str
    sistema_opcoes_texto: str
    sistema_disponivel: bool
    sistema_motivo: str | None
    tem_conflito: bool
    conflito_texto: str | None


@dataclass(frozen=True)
class EstadoBateriaUI:
    presente: bool
    resumo_carga: str
    alimentacao_texto: str
    saude_potencia_texto: str
    saude_texto: str
    potencia_texto: str
    limite_carga_texto: str


@dataclass(frozen=True)
class EstadoRecursosOpcionaisUI:
    rgb_texto: str
    limite_carga_texto: str
    nota_sem_escrita: str


@dataclass(frozen=True)
class EstadoEquipamentoUI:
    modelo_texto: str
    bios_kernel_texto: str
    driver_acer_texto: str
    secure_boot_texto: str
    dgpu_texto: str


@dataclass(frozen=True)
class EstadoPainel:
    origem: str
    origem_texto: str
    eh_simulado: bool
    modo_texto: str
    somente_leitura: bool
    banner_visivel: bool
    banner_titulo: str
    banner_tom: str  # "simulado" | "erro" | "normal"
    sensores: tuple[ItemSensorUI, ...]
    ventoinhas: tuple[ItemVentoinhaUI, ...]
    perfis: EstadoPerfisUI
    bateria: EstadoBateriaUI
    recursos_opcionais: EstadoRecursosOpcionaisUI
    equipamento: EstadoEquipamentoUI
    avisos: tuple[str, ...]
    coletado_em_iso: str
    horario_texto: str
    desatualizado: bool = False
    erro_coleta: str | None = None
    controles_escrita_expostos: bool = False


def formatar_horario_local(coletado_em_iso: str) -> str:
    """Converte timestamp ISO-8601 para hora local HH:MM:SS."""
    if not coletado_em_iso:
        return "horário indisponível"
    try:
        dt = datetime.fromisoformat(coletado_em_iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%H:%M:%S")
    except ValueError:
        return "horário indisponível"


def telemetria_termica_valida(
    estado: EstadoPainel | None,
    *,
    agora: datetime | None = None,
    validade_segundos: int = 10,
) -> bool:
    """Retorna verdadeiro apenas para temperatura Acer real, válida e recente.

    Uma leitura de CPU ou GPU é necessária para autorizar uma ação da interface.
    Amostras simuladas, sem fuso, futuras, antigas ou desatualizadas falham fechadas.
    """
    if estado is None or estado.eh_simulado or estado.desatualizado:
        return False
    try:
        coletado_em = datetime.fromisoformat(estado.coletado_em_iso)
    except (TypeError, ValueError):
        return False
    if coletado_em.tzinfo is None or coletado_em.utcoffset() is None:
        return False
    instante = agora or datetime.now(timezone.utc)
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    idade = (instante.astimezone(timezone.utc) - coletado_em.astimezone(timezone.utc)).total_seconds()
    if idade < 0 or idade > validade_segundos:
        return False
    return any(
        sensor.chave in {"cpu", "gpu"}
        and sensor.disponivel
        and sensor.temperatura_c is not None
        and 0.0 < sensor.temperatura_c < 150.0
        for sensor in estado.sensores
    )


def _formatar_numero_pt(valor: float, casas: int = 1) -> str:
    texto = f"{valor:.{casas}f}".rstrip("0").rstrip(".")
    return texto.replace(".", ",")


def _nivel_temperatura(temp_c: float) -> str:
    if temp_c >= 85.0:
        return "critico"
    if temp_c >= 75.0:
        return "atencao"
    return "normal"


def _construir_sensor(sensor: LeituraSensor, dgpu_estado: str | None) -> ItemSensorUI:
    gpu_suspensa = sensor.chave == "gpu" and dgpu_estado == "suspended"

    if not sensor.disponivel or sensor.temperatura_c is None:
        motivo = sensor.motivo_indisponivel or (
            "GPU suspensa (economia de energia)" if gpu_suspensa else "Sensor indisponível"
        )
        badge = "Suspensa" if gpu_suspensa else "Indisponível"
        return ItemSensorUI(
            chave=sensor.chave,
            rotulo=sensor.rotulo,
            valor_texto="Indisponível",
            detalhe=motivo,
            badge_texto=badge,
            disponivel=False,
            nivel_alerta="indisponivel",
            rotulo_acessivel=f"{sensor.rotulo}: temperatura indisponível. {motivo}.",
            temperatura_c=None,
        )

    valor_texto = formatar_temperatura_pt(sensor.temperatura_c)
    nivel = _nivel_temperatura(sensor.temperatura_c)
    badge = None
    if nivel == "critico":
        badge = "Alta"
    elif nivel == "atencao":
        badge = "Elevada"

    detalhe = "Leitura ativa" if sensor.chave != "gpu" else "GPU dedicada ativa"
    return ItemSensorUI(
        chave=sensor.chave,
        rotulo=sensor.rotulo,
        valor_texto=valor_texto,
        detalhe=detalhe,
        badge_texto=badge,
        disponivel=True,
        nivel_alerta=nivel,
        rotulo_acessivel=f"{sensor.rotulo}: {valor_texto}. {detalhe}.",
        temperatura_c=sensor.temperatura_c,
    )


def _construir_ventoinha(ventoinha: LeituraVentoinha) -> ItemVentoinhaUI:
    modo_texto = (
        ROTULOS_MODO_VENTOINHA.get(ventoinha.modo_firmware, ventoinha.modo_firmware)
        if ventoinha.modo_firmware
        else "Indisponível"
    )

    if not ventoinha.disponivel or ventoinha.rpm is None:
        motivo = ventoinha.motivo_indisponivel or "Sensor de rotação indisponível"
        return ItemVentoinhaUI(
            chave=ventoinha.chave,
            rotulo=ventoinha.rotulo,
            rpm_texto="Indisponível",
            modo_texto=modo_texto,
            detalhe=motivo,
            disponivel=False,
            parada_valida=False,
            rotulo_acessivel=f"{ventoinha.rotulo}: rotação indisponível. {motivo}.",
        )

    rpm_texto = formatar_rpm_pt(ventoinha.rpm)
    parada_valida = ventoinha.rpm == 0
    if parada_valida:
        detalhe = f"Ventoinha parada (0 rpm válidos) • Modo: {modo_texto}"
    else:
        detalhe = f"Modo: {modo_texto}"

    return ItemVentoinhaUI(
        chave=ventoinha.chave,
        rotulo=ventoinha.rotulo,
        rpm_texto=rpm_texto,
        modo_texto=modo_texto,
        detalhe=detalhe,
        disponivel=True,
        parada_valida=parada_valida,
        rotulo_acessivel=f"{ventoinha.rotulo}: {rpm_texto}. {detalhe}.",
    )


def _construir_perfis(
    perfil_termico: EstadoPerfilTermico,
    energia_sistema: EstadoEnergiaSistema,
) -> EstadoPerfisUI:
    acer_opcoes = (
        ", ".join(rotulo_perfil_termico(op) for op in perfil_termico.opcoes)
        if perfil_termico.opcoes
        else "Nenhuma opção reportada"
    )
    sistema_opcoes = (
        ", ".join(rotulo_perfil_energia(op) for op in energia_sistema.opcoes)
        if energia_sistema.opcoes
        else "Nenhuma opção reportada"
    )

    conflito = energia_sistema.conflito_potencial
    return EstadoPerfisUI(
        acer_ativo=perfil_termico.rotulo_ativo if perfil_termico.disponivel else "Indisponível",
        acer_fonte=perfil_termico.fonte or "Indisponível",
        acer_opcoes_texto=acer_opcoes,
        acer_opcoes=perfil_termico.opcoes,
        acer_disponivel=perfil_termico.disponivel,
        acer_motivo=perfil_termico.motivo_indisponivel,
        sistema_ativo=energia_sistema.rotulo_ativo if energia_sistema.disponivel else "Indisponível",
        sistema_servico=energia_sistema.servico or "Indisponível",
        sistema_opcoes_texto=sistema_opcoes,
        sistema_disponivel=energia_sistema.disponivel,
        sistema_motivo=energia_sistema.motivo_indisponivel,
        tem_conflito=bool(conflito),
        conflito_texto=conflito,
    )


def _construir_bateria(bateria: EstadoBateria) -> EstadoBateriaUI:
    if not bateria.presente:
        return EstadoBateriaUI(
            presente=False,
            resumo_carga="Bateria ausente ou não detectada",
            alimentacao_texto="Indisponível",
            saude_potencia_texto="Saúde e potência indisponíveis",
            saude_texto="Indisponível",
            potencia_texto="Indisponível",
            limite_carga_texto=TEXTO_RECURSO_AUSENTE_CICLO_1,
        )

    partes_carga: list[str] = []
    if bateria.carga_pct is not None:
        partes_carga.append(f"{bateria.carga_pct}%")
    if bateria.status:
        partes_carga.append(bateria.status)
    resumo_carga = " • ".join(partes_carga) if partes_carga else "Indisponível"

    if bateria.energia_ac is True:
        alimentacao = "Conectado à tomada (AC)"
    elif bateria.energia_ac is False:
        alimentacao = "Operando na bateria"
    else:
        alimentacao = "Indisponível"

    saude = f"{_formatar_numero_pt(bateria.saude_pct)}%" if bateria.saude_pct is not None else "Indisponível"
    potencia = f"{_formatar_numero_pt(bateria.potencia_w)} W" if bateria.potencia_w is not None else "Indisponível"
    partes_sp: list[str] = []
    if bateria.saude_pct is not None:
        partes_sp.append(f"Saúde: {saude}")
    if bateria.potencia_w is not None:
        partes_sp.append(f"Potência: {potencia}")
    saude_potencia = " • ".join(partes_sp) if partes_sp else "Saúde e potência indisponíveis"

    if bateria.limite_carga_suportado and bateria.limite_carga_pct is not None:
        limite = f"{bateria.limite_carga_pct}% (somente leitura no Ciclo 1)"
    elif bateria.limite_carga_suportado:
        limite = "Suportado (sem valor ativo; somente leitura no Ciclo 1)"
    else:
        limite = TEXTO_RECURSO_AUSENTE_CICLO_1

    return EstadoBateriaUI(
        presente=True,
        resumo_carga=resumo_carga,
        alimentacao_texto=alimentacao,
        saude_potencia_texto=saude_potencia,
        saude_texto=saude,
        potencia_texto=potencia,
        limite_carga_texto=limite,
    )


def _construir_recursos_opcionais(
    recursos: EstadoRecursosOpcionais,
    bateria: EstadoBateria,
) -> EstadoRecursosOpcionaisUI:
    if recursos.rgb_quatro_zonas_detectado:
        driver = f" ({recursos.rgb_driver})" if recursos.rgb_driver else ""
        rgb_texto = f"Detectado{driver} — somente leitura no Ciclo 1"
    else:
        rgb_texto = TEXTO_RECURSO_AUSENTE_CICLO_1

    if recursos.limite_carga_detectado or bateria.limite_carga_suportado:
        if bateria.limite_carga_pct is not None:
            limite_texto = f"Detectado ({bateria.limite_carga_pct}%) — somente leitura no Ciclo 1"
        else:
            limite_texto = "Detectado — somente leitura no Ciclo 1"
    else:
        limite_texto = TEXTO_RECURSO_AUSENTE_CICLO_1

    return EstadoRecursosOpcionaisUI(
        rgb_texto=rgb_texto,
        limite_carga_texto=limite_texto,
        nota_sem_escrita=TEXTO_NOTA_SEM_ESCRITA,
    )


def _construir_equipamento(
    equipamento: IdentificacaoEquipamento,
    dgpu_estado: str | None,
) -> EstadoEquipamentoUI:
    partes_modelo = [p for p in (equipamento.fabricante, equipamento.modelo) if p]
    modelo_texto = " ".join(partes_modelo) if partes_modelo else "Equipamento não identificado"

    bios = equipamento.bios or "Indisponível"
    kernel = equipamento.kernel or "Indisponível"
    bios_kernel = f"BIOS: {bios} • Kernel: {kernel}"

    driver_acer = "Driver acer_wmi ativo" if equipamento.driver_acer_presente else "Driver acer_wmi ausente"
    if equipamento.secure_boot_ativo is True:
        secure_boot = "Secure Boot ativo"
    elif equipamento.secure_boot_ativo is False:
        secure_boot = "Secure Boot inativo"
    else:
        secure_boot = "Secure Boot indisponível"

    dgpu_texto = ROTULOS_DGPU.get(dgpu_estado, dgpu_estado) if dgpu_estado else "Indisponível"

    return EstadoEquipamentoUI(
        modelo_texto=modelo_texto,
        bios_kernel_texto=bios_kernel,
        driver_acer_texto=driver_acer,
        secure_boot_texto=secure_boot,
        dgpu_texto=dgpu_texto,
    )


def construir_estado_painel(snapshot: SnapshotSistema) -> EstadoPainel:
    """Transforma um SnapshotSistema imutável no modelo de apresentação da UI."""
    eh_simulado = snapshot.origem == "simulado"
    origem_texto = "Dados simulados" if eh_simulado else "Leitura real"

    sensores = tuple(
        _construir_sensor(sensor, snapshot.dgpu_estado) for sensor in snapshot.sensores
    )
    ventoinhas = tuple(
        _construir_ventoinha(ventoinha) for ventoinha in snapshot.ventoinhas
    )
    perfis = _construir_perfis(snapshot.perfil_termico, snapshot.energia_sistema)
    bateria = _construir_bateria(snapshot.bateria)
    recursos = _construir_recursos_opcionais(snapshot.recursos_opcionais, snapshot.bateria)
    equipamento = _construir_equipamento(snapshot.equipamento, snapshot.dgpu_estado)

    banner_visivel = eh_simulado
    banner_titulo = (
        "Dados simulados ativos — valores fictícios para validação, sem leitura física do equipamento."
        if eh_simulado
        else ""
    )
    banner_tom = "simulado" if eh_simulado else "normal"

    return EstadoPainel(
        origem=snapshot.origem,
        origem_texto=origem_texto,
        eh_simulado=eh_simulado,
        modo_texto=TEXTO_SOMENTE_LEITURA,
        somente_leitura=snapshot.somente_leitura,
        banner_visivel=banner_visivel,
        banner_titulo=banner_titulo,
        banner_tom=banner_tom,
        sensores=sensores,
        ventoinhas=ventoinhas,
        perfis=perfis,
        bateria=bateria,
        recursos_opcionais=recursos,
        equipamento=equipamento,
        avisos=snapshot.avisos,
        coletado_em_iso=snapshot.coletado_em,
        horario_texto=formatar_horario_local(snapshot.coletado_em),
        desatualizado=False,
        erro_coleta=None,
        controles_escrita_expostos=False,
    )


def marcar_erro_coleta(
    estado_anterior: EstadoPainel | None,
    erro: Exception | str,
) -> EstadoPainel:
    """Preserva o último estado válido marcando-o como desatualizado em caso de falha."""
    detalhe_erro = str(erro).strip() or "Erro desconhecido ao coletar dados"
    if estado_anterior is not None:
        mensagem = (
            f"Falha ao atualizar leituras ({detalhe_erro}). "
            f"Mantendo última leitura válida de {estado_anterior.horario_texto}."
        )
        banner_titulo = (
            f"Leitura desatualizada (última coleta às {estado_anterior.horario_texto})."
        )
        return replace(
            estado_anterior,
            banner_visivel=True,
            banner_titulo=banner_titulo,
            banner_tom="erro",
            desatualizado=True,
            erro_coleta=mensagem,
        )

    vazio = SnapshotSistema(
        origem="real",
        equipamento=IdentificacaoEquipamento(),
        avisos=(f"Falha na coleta inicial: {detalhe_erro}",),
    )
    base = construir_estado_painel(vazio)
    return replace(
        base,
        banner_visivel=True,
        banner_titulo="Não foi possível coletar leituras do sistema.",
        banner_tom="erro",
        desatualizado=True,
        erro_coleta=f"Falha na coleta inicial: {detalhe_erro}",
    )
