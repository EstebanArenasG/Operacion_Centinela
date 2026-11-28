"""Paso 5: puntaje de prioridad explicable y archivo final para negocio.

Método: tarjeta de puntos (scorecard) con reglas.
- Los puntos de cada señal se calculan con datos: 10 x ln(lift), medido en las
  órdenes de CALIBRACIÓN (enero a junio de 2026, resultado conocido).
- Se prueban en órdenes que el cálculo no vio: PRUEBA (julio a septiembre).
- Las señales de integridad del dato (proveedor inexistente, fecha inválida...)
  no dependen del lift: siempre llevan la orden a nivel ALTO.
- A igual riesgo, primero la orden de mayor valor dentro de su moneda.

Uso:
    python -m src.puntaje
Salida:
    output/resultado_priorizacion.csv   (órdenes de octubre y noviembre)
    docs/pesos_puntaje.csv              (puntos de cada señal y su evidencia)
    docs/evaluacion_puntaje.csv         (resultado en el periodo de prueba)
"""
import math
from datetime import date

import duckdb
import numpy as np
import pandas as pd

from src.config import ARCHIVO_RESULTADO, DATA_INTERIM, DOCS, FECHA_CORTE, OUTPUT

INICIO_PRUEBA = pd.Timestamp("2026-07-01")
MIN_CASOS = 30          # una señal con menos casos en calibración no es evidencia
LIFT_MINIMO = 1.10      # por debajo, la señal no aporta y no suma puntos
PUNTOS_INTEGRIDAD = 10
UMBRAL_ALTO = 9         # puntos de riesgo para nivel ALTO
UMBRAL_MEDIO = 4        # puntos de riesgo para nivel MEDIO

# nombre: (tipo, etiqueta para negocio, condición sobre la tabla analítica)
SENALES = {
    "facturado_mayor_pedido_orden": (
        "riesgo", "Facturado supera lo pedido",
        lambda d: d.valor_facturado > d.valor_orden * 1.01),
    "facturado_mayor_recibido": (
        "riesgo", "Facturado supera lo recibido",
        lambda d: d.pos_facturado_mayor_recibido > 0),
    "recepcion_incompleta_orden": (
        "riesgo", "Recepción incompleta vencida",
        lambda d: d.razon_recibido_vencido < 0.65),
    "factura_sin_recepcion": (
        "riesgo", "Factura sin recepción",
        lambda d: d.pos_factura_sin_recepcion > 0),
    "pagada_sin_contabilizar": (
        "riesgo", "Factura pagada sin registro contable",
        lambda d: d.n_pagadas_sin_contabilizar > 0),
    "vigente_sin_contabilizar": (
        "riesgo", "Factura registrada sin registro contable",
        lambda d: d.n_vigentes_sin_contabilizar > 0),
    "anulada_contabilizada": (
        "riesgo", "Factura anulada que sigue contabilizada",
        lambda d: d.n_anuladas_contabilizadas > 0),
    "descuadre_contable": (
        "riesgo", "Neto contable distinto al valor de la factura",
        lambda d: d.n_descuadre_contable > 0),
    "reproceso_contable": (
        "riesgo", "Factura reversada y vuelta a contabilizar",
        lambda d: d.n_reprocesos > 0),
    "proveedor_inexistente": (
        "integridad", "Proveedor no existe en el maestro",
        lambda d: d.proveedor_inexistente),
    "factura_proveedor_inexistente": (
        "integridad", "Factura de proveedor inexistente",
        lambda d: d.n_facturas_proveedor_inexistente > 0),
    "fecha_orden_invalida": (
        "integridad", "Fecha de la orden inválida",
        lambda d: d.fecha_orden_invalida),
    "recepcion_no_positiva": (
        "integridad", "Recepción con cantidad cero o negativa",
        lambda d: d.n_recepciones_no_positivas > 0),
    # Controles: no predicen incidencias (lift < 1), pero se informan en la explicación.
    "mismo_solicitante_recibe": (
        "control", "Quien solicitó la orden también registró la recepción",
        lambda d: d.n_rec_mismo_solicitante > 0),
    "recepcion_usuario_inactivo": (
        "control", "Recepción registrada por un usuario inactivo",
        lambda d: d.n_rec_usuario_inactivo > 0),
}


def miles(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def detalle(senal: str, r: pd.Series) -> str:
    """Frase concreta, con las cifras de la orden, para cada señal."""
    n = lambda c: int(r[c]) if pd.notna(r[c]) else 0
    textos = {
        "facturado_mayor_pedido_orden": lambda: (
            f"se ha facturado el {r.valor_facturado / r.valor_orden:.0%} del valor pedido "
            f"({miles(r.valor_facturado)} frente a {miles(r.valor_orden)} {r.moneda})"),
        "facturado_mayor_recibido": lambda: (
            f"{n('pos_facturado_mayor_recibido')} posición(es) con más cantidad facturada que recibida"),
        "recepcion_incompleta_orden": lambda: (
            f"solo se ha recibido el {r.razon_recibido_vencido:.0%} de lo pedido en posiciones "
            f"con entrega vencida hace más de 30 días"),
        "factura_sin_recepcion": lambda: (
            f"{n('pos_factura_sin_recepcion')} posición(es) facturadas sin ninguna recepción"),
        "pagada_sin_contabilizar": lambda: (
            f"{n('n_pagadas_sin_contabilizar')} factura(s) pagadas sin registro contable vigente"),
        "vigente_sin_contabilizar": lambda: (
            f"{n('n_vigentes_sin_contabilizar')} factura(s) pendientes de pago sin contabilizar"),
        "anulada_contabilizada": lambda: (
            f"{n('n_anuladas_contabilizadas')} factura(s) anuladas que siguen contabilizadas"),
        "descuadre_contable": lambda: (
            f"{n('n_descuadre_contable')} factura(s) cuyo neto contable no coincide con su valor"),
        "reproceso_contable": lambda: (
            f"{n('n_reprocesos')} factura(s) reversadas y vueltas a contabilizar"),
        "proveedor_inexistente": lambda: f"el proveedor {r.id_proveedor} no existe en el maestro",
        "factura_proveedor_inexistente": lambda: "tiene facturas de un proveedor que no existe en el maestro",
        "fecha_orden_invalida": lambda: "la fecha de la orden en el sistema es inválida",
        "recepcion_no_positiva": lambda: "tiene una recepción con cantidad cero o negativa",
        "mismo_solicitante_recibe": lambda: "quien solicitó la orden también registró la recepción",
        "recepcion_usuario_inactivo": lambda: "una recepción la registró un usuario hoy inactivo",
    }
    return textos[senal]()


def calcular_pesos(df: pd.DataFrame, calib: pd.Series) -> pd.DataFrame:
    base = df.loc[calib, "tuvo_incidencia"].mean()
    filas = []
    for nombre, (tipo, etiqueta, _) in SENALES.items():
        marcadas = calib & df[nombre]
        casos = int(marcadas.sum())
        tasa = df.loc[marcadas, "tuvo_incidencia"].mean() if casos else np.nan
        lift = tasa / base if casos else np.nan
        if tipo == "integridad":
            puntos, criterio = PUNTOS_INTEGRIDAD, "integridad del dato: nivel ALTO siempre"
        elif tipo == "control":
            puntos, criterio = 0, "control interno: se informa, no suma"
        elif casos < MIN_CASOS:
            puntos, criterio = 0, f"menos de {MIN_CASOS} casos"
        elif lift < LIFT_MINIMO:
            puntos, criterio = 0, f"lift menor a {LIFT_MINIMO}"
        else:
            puntos, criterio = max(1, round(10 * math.log(lift))), "10 x ln(lift)"
        filas.append({"senal": nombre, "tipo": tipo, "etiqueta": etiqueta,
                      "casos_calibracion": casos,
                      "tasa_incidencia": round(tasa, 3) if casos else None,
                      "lift": round(lift, 2) if casos else None,
                      "puntos": puntos, "criterio": criterio})
    print(f"Tasa base en calibración (ene-jun): {base:.2%}")
    return pd.DataFrame(filas)


def puntuar(df: pd.DataFrame, pesos: pd.DataFrame) -> pd.DataFrame:
    puntos = dict(zip(pesos.senal, pesos.puntos))
    riesgo = [s for s, (t, _, _) in SENALES.items() if t == "riesgo"]
    integridad = [s for s, (t, _, _) in SENALES.items() if t == "integridad"]

    df["puntaje_riesgo"] = sum(df[s].astype(int) * puntos[s] for s in riesgo + integridad)
    df["alerta_integridad"] = df[integridad].any(axis=1)
    percentil = df.percentil_valor_en_moneda.fillna(0)
    # A igual riesgo, la orden de mayor valor en su moneda va primero (factor 1 a 2).
    df["puntaje_prioridad"] = (df.puntaje_riesgo * (1 + percentil)).round(1)
    df["nivel_prioridad"] = np.select(
        [df.alerta_integridad, df.puntaje_riesgo >= UMBRAL_ALTO,
         df.puntaje_riesgo >= UMBRAL_MEDIO, df.puntaje_riesgo > 0],
        ["ALTO", "ALTO", "MEDIO", "BAJO"], default="SIN SEÑALES")
    return df


def evaluar(df: pd.DataFrame, prueba: pd.Series) -> pd.DataFrame:
    """Resultado del puntaje en julio-septiembre, órdenes que no se usaron para los pesos."""
    t = df[prueba]
    base = t.tuvo_incidencia.mean()
    filas = []
    for nivel in ["ALTO", "MEDIO", "BAJO", "SIN SEÑALES"]:
        g = t[t.nivel_prioridad == nivel]
        filas.append({"corte": f"nivel {nivel}", "ordenes": len(g),
                      "pct_ordenes": round(len(g) / len(t), 3),
                      "tasa_incidencia": round(g.tuvo_incidencia.mean(), 3) if len(g) else None,
                      "lift": round(g.tuvo_incidencia.mean() / base, 2) if len(g) else None,
                      "pct_incidencias_capturadas": round(g.tuvo_incidencia.sum() / t.tuvo_incidencia.sum(), 3)})
    # id_orden desempata: con empates de puntaje, el top-k debe ser siempre el mismo.
    orden = t.sort_values(["puntaje_riesgo", "puntaje_prioridad", "id_orden"],
                          ascending=[False, False, True])
    for pct in [0.10, 0.20, 0.30]:
        top = orden.head(int(len(orden) * pct))
        fila = {"corte": f"top {pct:.0%} por puntaje", "ordenes": len(top), "pct_ordenes": pct,
                "tasa_incidencia": round(top.tuvo_incidencia.mean(), 3),
                "lift": round(top.tuvo_incidencia.mean() / base, 2),
                "pct_incidencias_capturadas": round(top.tuvo_incidencia.sum() / t.tuvo_incidencia.sum(), 3)}
        for tipo in ["SOBREFACTURACION", "RECEPCION_INCOMPLETA", "REGISTRO_TARDIO"]:
            total_tipo = (t.tipo_incidencia == tipo).sum()
            fila[f"captura_{tipo.lower()}"] = round((top.tipo_incidencia == tipo).sum() / total_tipo, 3)
        filas.append(fila)
    print(f"Tasa base en prueba (jul-sep): {base:.2%}  |  órdenes: {len(t):,}")
    return pd.DataFrame(filas)


def explicar(df: pd.DataFrame, pesos: pd.DataFrame) -> pd.DataFrame:
    puntos = dict(zip(pesos.senal, pesos.puntos))
    etiquetas = {s: e for s, (_, e, _) in SENALES.items()}
    # Orden de importancia: integridad, luego riesgo por puntos, luego controles.
    prioridad = {s: (0 if t == "integridad" else 1 if t == "riesgo" else 2, -puntos[s])
                 for s, (t, _, _) in SENALES.items()}
    razones, explicaciones, listas = [], [], []
    for _, r in df.iterrows():
        activas = sorted([s for s in SENALES if r[s] and (puntos[s] > 0 or SENALES[s][0] == "control")],
                         key=lambda s: prioridad[s])
        con_puntos = [s for s in activas if SENALES[s][0] != "control"]
        valor = (f" Valor de la orden: {miles(r.valor_orden)} {r.moneda} "
                 f"(percentil {r.percentil_valor_en_moneda:.0%} en su moneda).") if pd.notna(r.valor_orden) else ""
        if not con_puntos:
            razones.append("Sin señales de riesgo")
            texto = "No se detectan señales de riesgo con la información disponible al corte."
            controles = [detalle(s, r) for s in activas]
            if controles:
                texto += " Control interno: " + "; ".join(controles) + "."
            explicaciones.append(texto + valor)
        else:
            razones.append(etiquetas[con_puntos[0]])
            frases = [detalle(s, r) for s in activas]
            texto = "Revisar: " + frases[0][0].upper() + frases[0][1:] + "."
            if len(frases) > 1:
                texto += " Además: " + "; ".join(frases[1:]) + "."
            explicaciones.append(texto + valor)
        listas.append(", ".join(activas))
    df["razon_principal"] = razones
    df["explicacion_para_negocio"] = explicaciones
    df["senales_detectadas"] = listas
    return df


def main() -> None:
    con = duckdb.connect()
    df = con.execute(
        f"SELECT * FROM read_parquet('{(DATA_INTERIM / 'tabla_analitica.parquet').as_posix()}')"
    ).df()
    df["fecha_orden"] = pd.to_datetime(df.fecha_orden)
    for nombre, (_, _, condicion) in SENALES.items():
        df[nombre] = condicion(df).fillna(False).astype(bool)

    validacion = df.grupo == "VALIDACION"
    calib = validacion & (df.fecha_orden < INICIO_PRUEBA)
    prueba = validacion & (df.fecha_orden >= INICIO_PRUEBA)

    pd.set_option("display.width", 240)
    pd.set_option("display.max_colwidth", 50)
    pesos = calcular_pesos(df, calib)
    pesos.to_csv(DOCS / "pesos_puntaje.csv", index=False)
    print("\n=== PESOS (calculados con enero a junio) ===")
    print(pesos.drop(columns="etiqueta").to_string(index=False))

    df = puntuar(df, pesos)
    evaluacion = evaluar(df, prueba)
    evaluacion.to_csv(DOCS / "evaluacion_puntaje.csv", index=False)
    print("\n=== EVALUACIÓN EN PRUEBA (julio a septiembre, no usados para los pesos) ===")
    print(evaluacion.to_string(index=False))

    # Archivo final: solo las órdenes a priorizar (octubre y noviembre, sin resultado aún).
    nivel_orden = {"ALTO": 0, "MEDIO": 1, "BAJO": 2, "SIN SEÑALES": 3}
    salida = df[df.grupo == "PRIORIZAR"].copy()
    salida = explicar(salida, pesos)
    salida["_n"] = salida.nivel_prioridad.map(nivel_orden)
    salida = salida.sort_values(["_n", "puntaje_prioridad", "valor_orden", "id_orden"],
                                ascending=[True, False, False, True])
    salida["ranking"] = range(1, len(salida) + 1)
    salida["fecha_generacion"] = date.today().isoformat()
    salida["fecha_corte"] = FECHA_CORTE
    columnas = ["id_orden", "puntaje_prioridad", "nivel_prioridad", "razon_principal",
                "explicacion_para_negocio", "fecha_generacion",
                "ranking", "fecha_corte", "puntaje_riesgo", "id_proveedor", "moneda",
                "valor_orden", "senales_detectadas"]
    OUTPUT.mkdir(exist_ok=True)
    salida[columnas].to_csv(ARCHIVO_RESULTADO, index=False, encoding="utf-8-sig")

    print("\n=== RESULTADO: ÓRDENES A PRIORIZAR POR NIVEL ===")
    print(salida.nivel_prioridad.value_counts().reindex(nivel_orden.keys()).to_string())
    print("\n=== RAZÓN PRINCIPAL (niveles ALTO y MEDIO) ===")
    print(salida[salida._n <= 1].razon_principal.value_counts().to_string())
    print("\n=== TOP 5 ===")
    for _, r in salida.head(5).iterrows():
        print(f"\n#{r.ranking} {r.id_orden} | {r.nivel_prioridad} | puntaje {r.puntaje_prioridad}\n   {r.explicacion_para_negocio}")
    print(f"\nArchivo final: {ARCHIVO_RESULTADO}")


if __name__ == "__main__":
    main()