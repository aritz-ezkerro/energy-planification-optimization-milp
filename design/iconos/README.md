# Iconos de los bloques: reglas comunes

Propuesta de diseño, todavía sin integrar en la app. Hoja de contactos: `hoja_contactos.png`.

## Lienzo

- SVG, `viewBox="0 0 64 64"`, sin texto, rásters, degradados ni recursos externos.
- Trazo único de 2,5. Las formas con más peso van rellenas, no con un trazo más grueso.
- Pocas masas grandes. Nada de rejillas, humo ni detalles que desaparezcan a 32 px.

## Papel: forma del marco

| Papel | Marco | Zona útil del dibujo (x, y) |
|---|---|---|
| Fuente | círculo, r 29,75 | 5 a 56 |
| Conversor | hexágono con puntas a los lados | x 10 a 56, y 12 a 52 |
| Almacenamiento | cápsula vertical, 42 x 60 | x 11 a 53, y 8 a 58 |
| Consumo y vertido a red | cuadrado redondeado, radio 11 | 8 a 58 |

El marco tiene relleno blanco y borde del color del vector. Así el icono se ve igual en tema claro y oscuro.
Los tubos del depósito pueden tocar el borde de la cápsula.

## Color

Dos colores por icono (tinta y vector) sobre blanco. La cogeneración usa tres porque tiene dos salidas.

| Uso | Color |
|---|---|
| Tinta (máquinas e infraestructura) | `#163247` (navy de marca) |
| Electricidad | `#2a78d6` |
| Calor | `#eb6834` |
| Frío | `#1baf7a` |
| Gas natural (solo) | `#eda100` |
| Combustibles: gasóleo, GLP, leña/biomasa, gasolina, biogás y suministro genérico | `#85827a` |
| Vector no fijo: industria y transporte | sin color de vector, marco en tinta |

El color del marco es el vector de salida (fuentes y conversores), el almacenado o el consumido.
El gris de combustible es una propuesta que el usuario no ha rebatido, no una decisión confirmada.
El turquesa de marca no se usa, para no confundirlo con el frío.

## Dónde va el detalle de vector

| Papel | Regla |
|---|---|
| Fuente | energía en color arriba (sol, palas, rayo, llama), infraestructura en tinta debajo. El suministro genérico es una flecha que sale |
| Conversor | máquina en tinta a la izquierda, salida en color a la derecha (flecha, llama, ondas, copo). Cogeneración: calor arriba y rayo abajo |
| Almacenamiento | contenido en color en la mitad inferior; en los depósitos, símbolo arriba (ondas = calor, copo = frío). Batería: tres celdas |
| Consumo | energía en color arriba, objeto en tinta debajo. En ACS las gotas caen bajo la ducha. La bombilla es toda en color sobre su casquillo |
| Vertido a red | flecha en color hacia la torre |

## Familias

- Eléctricas: misma torre en red eléctrica y vertido (cambian marco, rayo y flecha).
- Aire: bomba de calor y enfriadora comparten unidad con ventilador y solo cambia la salida.
- Depósitos: mismo cuerpo; cambian símbolo y color. La batería tiene borne y celdas para no parecer un depósito.
- Transporte: mismas ruedas en ligero y pesado.

El papel se distingue por el marco y el elemento por el dibujo, nunca solo por el color.

## Ficheros y claves actuales de la app

| Clave actual (`icon_key`) | Ficheros propuestos |
|---|---|
| `pv` | `pv_rooftop`, `pv_ground` |
| `wind` | `wind` (eólica), `wind_small` (minieólica) |
| `fuel` | `diesel`, `lpg`, `gasoline`, `biogas` |
| `transport` | `transport_light`, `transport_heavy` |
| `thermal_tank` (calor y frío) | `thermal_tank` (calor), `thermal_tank_cold` (frío) |

El resto conserva su nombre: `grid`, `natural_gas`, `biomass`, `supply`, `heat_pump`, `boiler`, `resistance`, `chp`, `chiller`, `battery`, `electricity_demand`, `heating`, `dhw`, `cooling`, `industry` y `export`.

## Pendiente al integrar

- `icon_uri` prefiere el PNG al SVG del mismo nombre: hay que retirar los PNG sustituidos.
- `icon_key` debe devolver las claves nuevas; sin eso, `pv_*`, `transport_*`, los combustibles y el depósito de frío no se usarán.
- `icon_key` da `biomass` a la caldera de biomasa. Con estas reglas es un conversor: debe usar `boiler`.
- `fuel` agrupa también hidrógeno y carbón, que no están en el catálogo de iconos. Podrían usar `supply`.
- Los colores son fijos (paleta clara); en tema oscuro no siguen la paleta oscura del lienzo.
