# Esquema de datos — milp_energy

`schema_version: 1`. La clave `scale` de ficheros anteriores se acepta en el escenario (y se ignora en `project.yaml`), pero ya no se escribe. Cualquier cambio incompatible incrementa la versión y añade una migración en `io/migrations.py`.

## 1. Unidades

**Internas (fijas):** MW, MWh, EUR, tCO2eq, EUR/MWh, tCO2eq/MWh, EUR/MW, EUR/MWh (capacidad energética), °C, adimensional (`-`).

**En la entrada:** cualquier unidad compatible que entienda `pint`, declarada explícitamente.

- En las series, en la cabecera: `demand_el [kW]`, `price_import [EUR/MWh]`, `ef_grid [kg/kWh]` (el CO2eq se sobreentiende en las columnas `ef_*`), `t_ambient [degC]`, `pv_cf [-]`.
- En el catálogo y el YAML, como cadena con número y unidad: `"1100 EUR/kW"`, `"0.202 t/MWh"`, `"25 a"`. Un número sin unidad se interpreta en la unidad interna **solo** en los campos que no admiten ambigüedad: fracciones (`-`), años y tasas. En el resto da error.

**Modos de validación** (`milp_energy.domain.quantities`):

- **Estricto** (`context={"strict_units": True}`): es el que usan `io.load_scenario` y `catalog.load_catalog` con los ficheros del usuario. Aplica la regla anterior.
- **Programático** (sin contexto): al construir objetos del dominio desde Python (tests, compilador), un número sin unidad se toma como ya expresado en la unidad interna. Las cadenas con unidad se siguen convirtiendo.
- La serialización JSON o YAML (`model_dump(mode="json")`) escribe `"<valor> <unidad interna>"`, por lo que se puede volver a cargar en modo estricto sin pérdidas.

## 2. Escenario (`scenarios/<nombre>.yaml`)

```yaml
schema_version: 1
name: distrito_base
description: Distrito residencial de 300 viviendas, escenario base
catalog: default                # "default" = catálogo incluido en el paquete; o ruta relativa a la raíz del proyecto

time:
  year: 2025                    # solo para etiquetar; el modelo siempre usa 8760 pasos
  periods: 8760
  timestep: "1 h"
  timezone: Europe/Madrid       # para mostrar resultados en hora local

economics:
  discount_rate: 0.05
  co2_price: "80 EUR/t"
  # project_lifetime: "25 a"    # P-ANN-PRJ; si falta, se hereda de project.yaml (lifetime)

constraints:
  co2_cap: "1500 t"             # tCO2eq/año; null = sin tope (C-CO2)
  co2_reduction: 0.4            # opcional: reducción frente al escenario actual (C-CO2-RED)
  co2_reference: "2300 t"       #   emisiones anuales del escenario actual (obligatorio con co2_reduction)
  max_investment: "2e6 EUR"     # opcional: presupuesto de inversión inicial (C-BUDGET)
  min_self_sufficiency: 0.3     # opcional: autosuficiencia eléctrica mínima (C-SS)

solver:
  name: highs                   # highs | gurobi
  mip_gap: 0.01
  time_limit: "600 s"
  threads: 0                    # 0 = automático
  slack:
    enabled: false              # true solo para diagnosticar (ADR 0006)
    auto_retry: true              # si es infactible, se resuelve de nuevo con holgura
    penalty: "1e5 EUR/MWh"
  warm_start: true              # solo HiGHS: arranque MIP redondeado desde la relajación LP (MATH_FORMULATION S-WARM)
  write_lp: true

timeseries: timeseries/distrito_base.parquet   # relativa a la raíz del proyecto (carpeta con project.yaml)

buses:
  - {id: el,   carrier: electricity}
  - {id: heat, carrier: heat_lt}
  - {id: cold, carrier: cold}
  - {id: gas,  carrier: natural_gas}

components:                      # todos admiten `entity: <id de entidad>` (celda; sin él, común).
                                 # y `subtype: <id de subtipo>` de esa entidad (ADR 0013).
                                 # El compilador ignora las dos etiquetas.
                                 # Renombrar una entidad cambia la etiqueta; borrarla borra sus equipos y demandas.
  - id: grid_import
    type: grid_import
    bus: el
    price: ts:price_import
    emission_factor: ts:ef_grid
    max_power: "5 MW"

  - id: grid_export
    type: grid_export
    bus: el
    price: ts:price_export      # ingreso positivo; el compilador lo pone con signo negativo en el coste
    max_power: "5 MW"

  - id: gas_supply
    type: commodity
    bus: gas
    price: "45 EUR/MWh"
    emission_factor: "0.202 t/MWh"

  - id: pv
    type: renewable
    bus: el
    technology: pv_rooftop      # referencia al catálogo
    profile: ts:pv_cf           # factor de capacidad [-]
    curtailable: true
    capacity: {existing: "0.2 MW", invest: true, max: "3 MW"}

  - id: hp
    type: heat_pump
    input: el
    output: heat
    technology: heat_pump_air_water
    cop: ts:cop_hp              # opcional; si falta se calcula con P-COP desde t_ambient
    capacity: {existing: "0 MW", invest: true, max: "4 MW"}   # sobre la salida térmica
    operation: {nonconvex: true, min_load: 0.3}

  - id: boiler
    type: boiler
    input: gas
    output: heat
    technology: gas_boiler
    capacity: {existing: "3 MW", invest: false}

  - id: chiller
    type: chiller
    input: el
    output: cold
    technology: chiller_air
    capacity: {existing: "0 MW", invest: true, max: "2 MW"}

  - id: battery
    type: storage
    bus: el
    technology: li_ion
    capacity: {existing_energy: "0 MWh", invest: true, max_energy: "10 MWh"}

  - id: tes
    type: storage
    bus: heat
    technology: water_tank
    capacity: {existing_energy: "0 MWh", invest: true, max_energy: "40 MWh"}

  - id: demand_el
    type: demand
    bus: el
    profile: ts:demand_el       # MW tras la conversión

  - id: demand_heat
    type: demand
    bus: heat
    profile: ts:demand_heat

  - id: demand_cold
    type: demand
    bus: cold
    profile: ts:demand_cold
```

### Tipos de componente del MVP

| `type` | Campos específicos | Convención de capacidad |
|---|---|---|
| `grid_import` | `bus`, `price`, `emission_factor`, `max_power` | flujo red→bus |
| `grid_export` | `bus`, `price`, `max_power` | flujo bus→red |
| `commodity` | `bus`, `price`, `emission_factor`, `max_power?` | flujo de suministro |
| `renewable` | `bus`, `technology`, `profile`, `curtailable` | potencia pico (salida) |
| `heat_pump` | `input`, `output`, `technology`, `cop?` | salida térmica |
| `boiler` | `input`, `output`, `technology` | salida térmica |
| `electric_heater` | `input`, `output`, `technology` | salida térmica |
| `chiller` | `input`, `output`, `technology`, `eer?` | salida de frío |
| `chp` | `input`, `output_el`, `output_heat`, `technology` | salida eléctrica |
| `storage` | `bus`, `technology` | capacidad energética (MWh); potencia por C-rate |
| `demand` | `bus`, `profile` | perfil absoluto (MW) |

**Valores:** número con unidad, o `ts:<columna>` para referenciar una serie. Cualquier parámetro del catálogo puede sobrescribirse en el componente con `overrides: {capex: "900 EUR/kW"}`.

**`capacity`:** `existing` (por defecto 0), `invest` (bool), `min` (tamaño mínimo si se instala, que activa la inversión no convexa), `max` (**obligatorio** si `invest: true`) y `fixed_cost` (coste fijo de instalación, que también activa la no convexidad).

**`operation`:** `nonconvex` (bool), `min_load` (fracción), `startup_cost` (EUR/arranque), `max_startups` (por año; en horizontes más cortos se prorratea como ⌈w·N⌉, MATH_FORMULATION W-PRORATE).

### 2.0 Proyecto (`project.yaml`, esquema 2, ADR 0008)

```yaml
schema_version: 2
name: Barrio Norte              # nombre libre (la carpeta es su versión sin espacios)
description: ''
lifetime: 25.0 a                # duración del proyecto N (P-ANN-PRJ), común a todos los escenarios
catalog: default
reference_scenario: actual      # el «Escenario actual»: referencia de comparación (obligatorio)
scenarios:                      # orden, título y descripción de cada escenarios/<id>.yaml
  actual: {title: Escenario actual, description: Estado de partida}
  futuro_2030: {title: Escenario futuro 2030, description: '', unconstrained: true,
                saved_constraints: {co2_cap: 500 t}}
```

- `unconstrained` registra la elección «Sin restricciones» del paso Restricciones (ADR 0009). Al activarla se vacían las restricciones del YAML del escenario y se guardan en `saved_constraints`, que se restauran al deshacerla. El solver solo lee el YAML del escenario.

- Un `project.yaml` anterior (sin `schema_version`) se adapta al abrirlo (`api.migrate_project`): se registran sus escenarios y el primero pasa a ser el actual. Sin `lifetime`, el paso Proyecto queda incompleto.
- Al cargar un escenario, `io` copia `lifetime` en `economics.project_lifetime` si el escenario no lo fija (`inherit_project_settings`); así lo usan también la CLI y las ejecuciones en segundo plano, y queda en `scenario.resolved.yaml`.

### 2.0.1 Consumos (`scenarios/consumptions/<id>.yaml`)

```yaml
schema_version: 1
entities:
  - id: residencial_tipo_a      # se deriva del nombre al guardar; no se edita (ADR 0009)
    name: Residencial tipo A
    units: 25                   # número de edificios iguales que representa (solo multiplica la demanda)
    sector: domestico           # opcional: domestico | servicios | industria | transporte
    building_type: multifamiliar  # opcional: unifamiliar | multifamiliar | oficina | docencia |
                                #   restaurante | residencia | comercio | hotel | salud | industrial | otro
    roof_area_m2: "12000 m**2"  # opcional: cubierta total del tipo (no por edificio)
    consumptions:
      - id: calefaccion         # también derivado del nombre
        name: Calefacción
        carrier: heat_lt
        annual: 9.0 MWh              # por unidad y año (kWh, MWh o GWh, de una lista)
        profile: calefaccion         # perfil de timeseries/profiles.parquet
        # circuit: Gas natural       # opcional: nombre del circuito que lo abastece (no con subtypes)
        # block: demanda_calor       # solo justo tras importar: id de su demanda antigua
    subtypes:                   # opcional (ADR 0013): reparte los consumos de calor del tipo
      - id: gas_natural         # derivado del nombre; se conserva al renombrar
        name: Gas natural
        units: 15               # edificios del subtipo; la suma de los subtipos = units del tipo
        heating: gas_boiler     # opcional: tecnología de categoría boiler del catálogo
        fuel_bus: bus_gas       # opcional: bus del combustible (alimentado por un commodity)
        # existing_power: "300 kW"  # opcional: potencia existente de TODOS sus edificios
      - {id: gasoleo, name: Gasóleo, units: 10, heating: gas_boiler, fuel_bus: bus_gasoleo}
hidden_profiles: [industria]      # perfiles quitados en este escenario (y en sus copias)
```

- Con `sector: transporte` no se admiten `building_type` ni `roof_area_m2`, y no se muestra «× N».
- `sector`, `building_type` y `roof_area_m2` son opcionales: una entidad sin sector aparece en «Sin clasificar». `annual` es por edificio; `units` multiplica solo la demanda. En una celda, media por edificio = total ÷ N.
- **`scale`** (edificio/distrito) ya no se escribe ni aparece en «Parámetros generales»; `Scenario` lo acepta y lo ignora.
- **Ids que siguen a los nombres** (`consumptions.assign_ids`): al guardar, los ids de entidades y consumos se recalculan a partir de sus nombres (únicos en el escenario y en la entidad). Un cambio de nombre se propaga a la demanda, a su bus, a su columna de la serie, a las conexiones y fusiones del diagrama y a los casos de variabilidad.
- El campo `group` (agrupación libre) se eliminó en ADR 0009: los ficheros antiguos se leen ignorándolo y se reescriben sin él al abrir el proyecto.

- **Perfiles** (`timeseries/profiles.parquet` + `.meta.yaml`, adimensionales): 8760 valores ≥ 0 que suman 1 (tolerancia 1e-6). La biblioteca por defecto (`scenarios/data/consumption_profiles.parquet`, origen en el `.yaml` contiguo) tiene curvas `sector_uso`: `unifamiliar`, `multifamiliar`, `oficina`, `docencia`, `hotel` y `restaurante` × `calefaccion`, `acs` y `electricidad`; además `transporte_ligero`, `transporte_pesado`, `transporte_publico` e `industria`, y una `refrigeracion` sintética. No hay perfil por defecto: hay que elegirlo en cada consumo. Se importan desde CSV o Excel (8784 valores: se quita el 29 de febrero), normalizándolos si se pide.
- **Demanda horaria:** $D_t = A\cdot N\cdot p_t/\Delta t$ (MW), con $\sum_t D_t\Delta t = A N$. Cada consumo genera una demanda `dem_<entidad>_<consumo>` (o su `block`) en `components` con `profile: ts:<id>`, y su columna en la serie del escenario (fuente «Consumos: …»).
- **Red eléctrica común (v0.3, ADR 0011).** Un consumo eléctrico creado de nuevo se conecta por defecto a un único bus `bus_electricidad` («Electricidad (red común)»), compartido por todas las entidades; los excedentes de FV de cubierta se comparten así entre celdas. Los proyectos existentes no se reagrupan al abrirlos: una demanda ya colocada conserva su bus, y si el usuario separa la red, guardar en Consumos lo respeta. Calor y frío siguen siendo un bus por entidad y vector. El campo opcional `circuit` de un consumo crea un bus propio `bus_<entidad>_<vector>_<slug(circuito)>`: consumos de la misma entidad, vector y circuito comparten bus (p. ej. calefacción y ACS de un combustible), y circuitos distintos nunca se juntan al renombrar ids.
- Sin circuito, las demandas de una misma entidad y vector comparten un bus, `bus_<entidad>_<vector>`, que en el diagrama se muestra como «<entidad> · <vector>» (`labels:` del fichero del diagrama). Si ese bus ya se fusionó en un grupo, un consumo nuevo se conecta al grupo. Un consumo que ya existía conserva su bus (aunque sea un grupo). Los ids generados se guardan en el diagrama (`consumptions:`) para saber qué borrar. Los proyectos con el esquema anterior (un bus por consumo, `bus_<entidad>_<consumo>`) se pasan a este al abrirlos: los buses de una misma entidad y vector se unen, también dentro de los grupos existentes.
- **Subtipos de edificio (v0.3, ADR 0013).** `subtypes` es opcional y no existe en transporte. Validación: la suma de `units` de los subtipos es exactamente la del tipo, nombres no vacíos y distintos (también como circuito), y un consumo de calor del tipo no puede llevar `circuit` (lo fija el subtipo). Todo lo que construye demandas, series, buses y celdas lee la **vista aplanada** (`consumptions.flatten`, `workspace.load_effective_consumptions`): cada consumo `heat_lt` del tipo pasa a uno por subtipo, id `<consumo>_<subtipo>` (demanda `dem_<entidad>_<consumo>_<subtipo>`), mismo perfil, circuito = nombre del subtipo (bus `bus_<entidad>_heat_lt_<slug(subtipo)>`) y anual × `units_subtipo / units`; la suma de las demandas de los subtipos es la del tipo. Electricidad y frío no se reparten. Un tipo sin subtipos da los mismos ids que antes. El fichero guarda la especificación con subtipos.
- **Caldera existente gestionada por subtipo.** Cada subtipo con `heating` genera al guardar un componente `boiler` `caldera_<entidad>_<subtipo>` con `entity`, `subtype`, `technology: <heating>`, `output` = bus de calor del subtipo, `input` = `fuel_bus` (si falta o no existe, queda como borrador en el diagrama y no llega al YAML) y `capacity: {existing: "<x> MW"}`, con $x$ = `existing_power` o, si está vacío, la punta horaria de calor del subtipo $\max_t \sum_c A_c N_s p_{c,t}/\Delta t$ (recalculada en cada guardado). Sus ids se guardan en el fichero del diagrama (clave `equipment`) y Diseño los muestra bloqueados. Borrar el subtipo o quitar su `heating` borra la caldera, sus casos de variabilidad y su bus si nadie más lo usa.
- Un escenario anterior a ADR 0008 importa sus demandas al abrir el paso Consumos: una entidad «Consumos del escenario» con un consumo por demanda (anual = $\sum D_t\Delta t$, perfil = $D_t\Delta t/$anual), mismas ids y mismos valores horarios.

### 2.1 Diagrama del escenario (`scenarios/diagrams/<nombre>.yaml`)

El editor del paso Escenario > Diagrama deriva `buses` y `components` del YAML anterior (un bloque es un bus o un componente, y una conexión es un campo de bus). El esquema no cambia. Lo que el YAML no puede guardar va en un fichero aparte, que la UI escribe junto al escenario:

```yaml
order:                          # orden de los bloques dentro de cada columna (ids)
  tech: [red_elec_res, pv_individual, heatpump, bateria]
  bus:  [bus_elec_res, bus_calor]
  load: [demanda_elec_res, demanda_calor, venta_red]
drafts:                         # bloques sin conectar o que no pasan el esquema: NO están en el YAML
  - {id: venta_red, type: grid_export, price: ts:price_export, max_power: 1 MW}
groups:                         # agrupaciones de vectores (ADR 0008)
  grupo_heat_lt_1:              # bus del grupo, el que aparece en el YAML
    members:                    # buses originales, tal como eran
      - {id: bus_residencial_a_calefaccion, carrier: heat_lt}
      - {id: bus_servicios_calor, carrier: heat_lt}
    links:                      # a qué bus apuntaba cada conexión antes de fusionar
      dem_residencial_a_calefaccion: {bus: bus_residencial_a_calefaccion}
      dem_servicios_calor: {bus: bus_servicios_calor}
consumptions: [dem_residencial_a_calefaccion, dem_servicios_calor]   # demandas generadas
equipment: [caldera_residencial_a_gas_natural]   # calderas existentes gestionadas por subtipo (ADR 0013)
labels:                         # nombre visible de los buses generados por Consumos
  bus_residencial_a_heat_lt: Residencial tipo A · calor
```

**Agrupar y disolver vectores.** Fusionar dos buses del mismo vector crea un bus de grupo que los sustituye en el YAML: todos sus consumos y tecnologías comparten un único balance (sigue siendo un solo nodo del modelo, C-BAL; no es una red multinodo). Disolver el grupo restaura los buses miembros y cada conexión a su bus original; una conexión creada después de fusionar vuelve al primer miembro. Eliminar un grupo lo disuelve.

Reglas:
- **Columnas:**
  - Tecnología: `grid_import`, `commodity`, `renewable`, convertidores y `storage`.
  - Bus: los buses.
  - Consumos: `demand` y `grid_export`.
- **Conexiones:**
  - suministro → bus (`bus`);
  - bus → convertidor (`input`) y convertidor → bus (`output`, `output_el` u `output_heat` según el vector);
  - bus ↔ almacenamiento (`bus`);
  - bus → consumo (`bus`).

  El vector del bus debe coincidir con el que exige el campo (mismas reglas que `validation`).
- Si falta el fichero o está dañado, se usa el orden del YAML y no hay borradores. Borrarlo no cambia el escenario.
- `milp-energy run`/`validate` y el compilador solo leen el YAML: los borradores no se optimizan.

**Bloques etiquetados por celda (v0.3).** Cada componente puede llevar `entity: <id de entidad>` en el escenario: el equipo pertenece a esa celda (un edificio tipo repetido N veces). Sin `entity` es común (FV en suelo, eólica, red, suministros, baterías comunitarias). El compilador lo ignora: no hay restricciones ni términos nuevos, y el autoconsumo solo se conoce para el conjunto (ADR 0011, enfoque A). `scenarios/cells.py::build_cells` agrupa los equipos por celda y sector; el límite de FV de cubierta de una celda se propone con P-ROOF. Al renombrar una entidad se actualiza la etiqueta de sus equipos; al borrarla se borran sus equipos tras confirmación. Un componente puede llevar además `subtype: <id de subtipo>` de su entidad (ADR 0013): `build_cells` le da una línea propia por subtipo («Caldera de gas · Gasóleo», media por edificio sobre los edificios del subtipo); sin etiqueta, o si no nombra un subtipo de la entidad, cuenta para el tipo entero. Al renombrar un subtipo se actualiza esta etiqueta, y al cambiarla en Diseño el puerto de calor pasa al bus del nuevo subtipo. También se ignora en el compilador.

**Escenario por defecto** (plantilla `community`, `milp-energy init --template community`):
- buses `bus_elec_res`, `bus_elec_serv`, `bus_calor` y `bus_gas`;
- red eléctrica en cada bus eléctrico (dos `grid_import`) y red de gas;
- `pv_individual` (FV en cubierta) y `bateria` en el bus residencial; `pv_comunal` (FV en suelo) en el de servicios;
- `heatpump` (del bus eléctrico residencial al de calor) y `caldera_gas` de respaldo;
- demandas `demand_el_res`, `demand_el_serv` y `demand_heat`, con series sintéticas.

`tests/snapshots/community_base.yaml` guarda el YAML que genera el diagrama.

## 3. Variantes y barridos

```yaml
# scenarios/variants/co2_cap_500.yaml
base: ../base.yaml
name: co2_cap_500
overrides:
  constraints.co2_cap: "500 t"
  components[pv].capacity.max: "5 MW"
```

```yaml
# scenarios/sweeps/co2_price.yaml
base: ../base.yaml
name: sweep_co2_price
parameter: economics.co2_price
values: ["0 EUR/t", "50 EUR/t", "100 EUR/t", "150 EUR/t", "200 EUR/t"]
```

Rutas de override: notación con puntos, y `nombre[<id>]` para seleccionar por id un elemento de una lista (`components[pv]`, `buses[el]`).

Reglas (`scenarios/overrides.py`):
- `base` es relativa al fichero. Puede ser otra variante; se admiten hasta 5 niveles de anidamiento, para detectar ciclos.
- Una variante toma su `name` (identificador) y aplica `overrides` sobre el escenario base resuelto.
- Si un mapa intermedio no existe o es `null`, se crea (p. ej. `constraints.co2_cap` con `constraints: null`). En cambio, el id de una lista debe existir, y una ruta no puede terminar en un elemento de lista entero.
- Un barrido tiene `parameter`, `values` (al menos uno), `description` opcional y `overrides` comunes opcionales, que se aplican antes del parámetro. El punto `i` (base 0) se llama `<name>_<i+1>`, y sus ejecuciones llevan como variante `<name>: <parameter>=<valor>`.
- Los errores de ruta se acumulan y se devuelven juntos. Después, el escenario resuelto pasa por la validación normal (esquema estricto, referencias, series...); en un barrido, cada error lleva delante el punto en el que ocurre.
- Desde la UI, las variantes se guardan en `scenarios/variants/<name>.yaml` y los barridos en `scenarios/sweeps/<name>.yaml`. En la CLI: `milp-energy validate <fichero>` valida una variante o todos los puntos de un barrido; `milp-energy run <barrido> --point <i>` resuelve un punto, y `milp-energy sweep <barrido>` los resuelve todos.

### 3.1 Variabilidad (`scenarios/variability/<id>.yaml`, ADR 0008)

```yaml
cases:
  - {parameter: "components[red_elec].price", percent: -50}
  - {parameter: "consumption:residencial_a/calefaccion", percent: 20}
```

- Cada caso cambia **un único** parámetro multiplicándolo por $1 + \%/100$ (> −100 %, ≠ 0). Parámetros: precios, factores de emisión, potencias máximas y capacidades de los componentes, CAPEX del catálogo (como `overrides`), precio y tope de CO₂, tasa de descuento, presupuesto, y consumos (`consumption:<entidad>/<consumo>` o `entity:<entidad>`).
- Nombre automático: `variabilidad_<parámetro>_<±porcentaje>`, p. ej. `variabilidad_precio_red_electrica_-50`.
- Al ejecutar, cada caso se reconstruye desde el escenario actual de su origen en `scenarios/variability/<id>/<caso>.yaml` (escenario completo). Si el parámetro es una serie (`ts:`), se escribe una copia escalada (`<columna>__var`) en `timeseries/variability/<id>/<caso>.parquet`. La ejecución lleva como variante el nombre del caso y queda asociada al escenario de origen por la carpeta.

## 4. Series temporales

**Importación (CSV o Excel):**

- La primera columna es `timestamp` (ISO 8601 **con desfase horario** o en UTC, p. ej. `2025-01-01T00:00:00+01:00`) **o** `hour` (entero de 0 a 8759).
- Las marcas temporales sin zona horaria se rechazan, salvo que se pase `--timezone` en la importación. En ese caso se localizan con `ambiguous="infer"` y se informa del cambio de hora.
- La marca indica el **inicio** del intervalo.
- 8784 valores → se elimina el 29 de febrero (P-LEAP). Cualquier otra longitud distinta de 8760 da error.
- Si hay NaN, error con la lista de filas. No se interpola en silencio. La opción `--fill linear` es explícita y queda registrada en `.meta.yaml`.
- CSV en UTF-8 con separador `,` y decimal `.`; con `--sep ";" --decimal ","` se admite el formato europeo.

**Almacenamiento interno:** `timeseries/<nombre>.parquet` en formato ancho, índice entero 0..8759 y valores en unidades internas. Al lado, `<nombre>.meta.yaml`:

```yaml
columns:
  demand_el: {unit_internal: MW, unit_source: kW, source: "medida contador 2024", imported_at: 2026-11-27}
  pv_cf: {unit_internal: "-", unit_source: "-", source: "PVGIS 2020, 30º sur"}
```

**Rangos que se validan** (`validation/checks.py`, según el campo que referencia la serie o la constante): factores de capacidad en [0, 1]; demandas ≥ 0; COP en [1, 10]; EER en [1, 15]; factores de emisión en [0, 2] t/MWh; precios en [−500, 5000] EUR/MWh (aviso fuera de [−50, 1000]); temperatura ambiente en [−40, 50] °C.

**Temperatura ambiente para P-COP:** si una bomba de calor no tiene `cop`, la tabla de series debe incluir la columna `t_ambient` en °C.

## 5. Catálogo tecnológico (`src/milp_energy/catalog/data/technologies.yaml`)

El catálogo por defecto va dentro del paquete (`catalog: default`) y es de solo lectura. Un proyecto puede usar su propia copia con `catalog: <ruta relativa>`; la página Catálogo la crea como `catalog.yaml` en la raíz del proyecto.

```yaml
catalog_version: 1
technologies:
  pv_rooftop:
    category: renewable
    name: FV en cubierta
    capex: "1100 EUR/kW"
    fom: "1.5 %/a"          # % del CAPEX al año → se convierte a EUR/(MW·a)
    vom: "0 EUR/MWh"
    lifetime: "25 a"
    source: "VALOR PROVISIONAL — verificar con DEA Technology Data"
  heat_pump_air_water:
    category: heat_pump
    capex: "900 EUR/kW"
    fom: "2 %/a"
    lifetime: "20 a"
    carnot_efficiency: 0.45
    sink_temperature: "55 degC"
    cop_max: 6
    source: "VALOR PROVISIONAL — verificar"
  li_ion:
    category: storage
    capex_energy: "300 EUR/kWh"
    capex_power: "0 EUR/kW"
    fom: "1 %/a"
    lifetime: "15 a"
    efficiency_charge: 0.95
    efficiency_discharge: 0.95
    self_discharge: "0.0001 1/h"
    c_rate_charge: "0.5 1/h"
    c_rate_discharge: "0.5 1/h"
    min_soc: 0.1
    source: "VALOR PROVISIONAL — verificar"
```

Campos comunes: `category`, `name`, `capex` (o `capex_energy`/`capex_power` en almacenamiento), `fom`, `vom`, `lifetime`, `efficiency` (o los campos específicos de cada tipo), `fixed_cost?`, `min_size?` y `source` (**obligatorio**). Todos los valores iniciales son provisionales hasta que se revisen con la fuente indicada.

## 6. Resultados (`results/<run_id>/`)

| Fichero | Contenido |
|---|---|
| `manifest.json` | `run_id`, escenario, variante, `input_sha256` (escenario resuelto + series + catálogo), versiones (`milp_energy`, `oemof.solph`, `pyomo`, `highspy`, `pandas`), opciones del solver, `status` de la ejecución y `message`, `termination_condition`, objetivo, cota dual, gap, tiempos (`compile_seconds`, `solve_seconds`, `postprocess_seconds`), nº de variables (continuas y binarias) y restricciones, holgura total, `retried_with_slack`, avisos del solver y resultado de cada comprobación V-* (`checks_ok`). Se escribe siempre, también si la ejecución es infactible o falla |
| `entities.json` | `{"entities": [...]}`: copia de las entidades de Consumos al empezar la ejecución (`id, name, sector, building_type, units, roof_area_m2, annual_MWh` = MWh/a de todas las unidades por vector; `roof_area_m2` es un número en m²; `subtypes` = `[{id, name, units}]`, solo si la entidad tiene subtipos de edificio). Un caso de variabilidad copia las de su escenario de origen (sin el factor del caso); una variante o un barrido, las de su `base:`; no existe en ejecuciones antiguas |
| `scenario.resolved.yaml` | `scenario` (el escenario tal como se ejecutó) y `resolved_technologies` (parámetros de cada componente tras fusionar catálogo y overrides) |
| `flows.parquet` | formato largo: `t, flow_id, source, target, carrier, value_MW` |
| `storage.parquet` | `t, storage_id, energy_MWh, charge_MW, discharge_MW` (`energy_MWh` = contenido al **final** del paso `t`) |
| `status.parquet` | `t, flow_id, on` (binarias de operación) |
| `capacities.parquet` | `component_id, flow_id, unit, existing, new, total, installed` (`unit` = MW por flujo; MWh y `flow_id` vacío para la energía de los almacenamientos; los límites de red aparecen como capacidad existente) |
| `costs.parquet` | `component_id, cost_type (capex/fom/var/co2/startup/slack), value_EUR` en el horizonte; `fom` incluye O-FOM-EX y la exportación aparece como `var` negativo |
| `kpis.json` | los KPI de `MATH_FORMULATION.md` §7 |
| `balance_check.json` | error máximo absoluto y relativo por bus, resultado ok/fallo y el resultado de todas las comprobaciones V-* |
| `model.lp`, `solver.log` | auditoría (`solver_relaxation.log`: log de la relajación LP cuando se usa `warm_start`) |
| `process.log` | salida del proceso hijo (solo en ejecuciones en segundo plano, `jobs/`) |
| `results.xlsx` | hojas: KPIs, Capacidades, Costes, Flujos horarios (formato ancho) |
