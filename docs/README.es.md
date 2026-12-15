<h1 align="center">Bienvenido a eu-ai-act-agent 👋</h1>
<p>
  <a href="https://github.com/cryptoblinx/eu-ai-act-agent/actions/workflows/test.yml" target="_blank">
    <img alt="Tests" src="https://github.com/cryptoblinx/eu-ai-act-agent/actions/workflows/test.yml/badge.svg" />
  </a>
  <a href="https://github.com/cryptoblinx/eu-ai-act-agent/graphs/commit-activity" target="_blank">
    <img alt="Maintenance" src="https://img.shields.io/badge/Maintained%3F-yes-green.svg" />
  </a>
  <a href="../LICENSE" target="_blank">
    <img alt="License: AGPL-3.0" src="https://img.shields.io/github/license/cryptoblinx/eu-ai-act-agent" />
  </a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-blue.svg" />
</p>

> Un agente de información sobre el cumplimiento de la ley europea de IA, de código abierto. Contesta con citas de los textos oficiales. No es asesoría jurídica.

[English version](../README.md)

Le haces una pregunta sobre el Reglamento (UE) 2024/1689, modificado por el Omnibus digital sobre IA (Reglamento (UE) 2026/1744). Busca en una biblioteca de fuentes oficiales que vive en tu propio equipo y contesta con el artículo, la fuente, la fecha de la versión que leyó y el enlace. Si la biblioteca no cubre la pregunta, lo dice y no sigue.

Funciona desde la línea de comandos y está pensado para quien se maneja bien ahí: consultores, equipos internos y desarrolladores que preparan revisiones de la ley de IA y quieren cada afirmación atada a un texto que se pueda abrir.

## Qué es y qué no es

Es una ayuda para investigar. Lee textos oficiales y te dice qué obligación parece aplicarse y en qué estado está. Las conclusiones las valida un abogado.

Nunca dice que una empresa «cumple». La palabra está en una lista de expresiones vetadas, junto con «compliant», «es legal» y sus variantes. Una respuesta que use alguna vuelve al modelo con el motivo y, si el modelo insiste, se rechaza.

Este proyecto es independiente. No tiene relación con la Unión Europea, la Comisión Europea ni AESIA (la Agencia Española de Supervisión de Inteligencia Artificial), y ninguna de ellas lo patrocina ni lo respalda.

## Qué hace

- `ask` contesta una pregunta con citas. Cada conclusión lleva un estado: aplica y está cubierto, aplica y falta, dudoso (para el abogado), no aplica o riesgo asumido.
- `report` redacta el borrador del informe de revisión de una empresa a partir de un archivo de notas que escribes tú: un resumen, una tabla por sistema de IA, un plan por prioridad, los datos en los que se apoya, las versiones que leyó y el aviso. Una persona revisa el borrador antes de que salga.
- `exam` pasa 20 casos con respuesta conocida y puntúa al agente, para que lo midas antes de fiarte de él.
- `library` descarga las fuentes oficiales, las indexa en tu equipo y te avisa cuando EUR-Lex publica una versión consolidada más nueva del Reglamento. `library check` mide la búsqueda sin llamar a ningún modelo.

## Primeros pasos

Necesitas Python 3.10 o posterior y acceso a la API de Claude.

```bash
git clone https://github.com/cryptoblinx/eu-ai-act-agent
cd eu-ai-act-agent
python -m venv .venv
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip install -e .
```

Inicia sesión en la API de Claude con `ant auth login`, o define `ANTHROPIC_API_KEY` en tu entorno.

```bash
bin/eu-ai-act-agent library refresh
bin/eu-ai-act-agent ask "¿Quién tiene que avisar de que se habla con un chatbot, el proveedor o el responsable del despliegue?"
bin/eu-ai-act-agent report "Clínica Dental Ejemplo" notas.md --date 2026-12-10 --lang es
bin/eu-ai-act-agent exam
```

En Windows usa `bin\eu-ai-act-agent`. Después de `pip install -e .` también tienes el comando `eu-ai-act-agent` en tu ruta.

El primer refresco descarga 51 documentos y tarda varios minutos. Hace una pausa entre descargas porque EUR-Lex frena a los clientes que piden demasiado rápido. Si aun así EUR-Lex bloquea algún documento, el refresco lo nombra, carga el resto y termina con código 1. Vuelve a ejecutarlo unos minutos después.

Las respuestas salen en el idioma de la pregunta. Los informes salen en inglés salvo que pidas `--lang es`.

La búsqueda por significado es opcional. Si tienes [Ollama](https://ollama.com) en marcha, descarga el modelo de embeddings antes del primer refresco y el agente lo usará:

```bash
ollama pull bge-m3
```

Sin Ollama el agente busca por palabras y funciona igual que antes. Los detalles están en [Búsqueda por significado](#búsqueda-por-significado).

## Cómo razona

Todas las respuestas siguen los mismos ocho pasos y se saltan los que la pregunta no necesita:

1. ¿Hay un sistema de IA (artículo 3, punto 1, y las directrices de la Comisión sobre la definición)?
2. ¿Se aplica la ley (artículo 2)?
3. ¿Qué papel tiene la empresa en cada sistema (artículos 3 y 25)?
4. ¿Hay prácticas prohibidas (artículo 5)?
5. ¿Es de alto riesgo (anexos I y III, artículo 6, apartado 3)?
6. Transparencia (artículo 50).
7. Alfabetización en IA (artículo 4).
8. Cruces con otras leyes, como el RGPD. Se señalan y se dejan para el abogado.

El modelo solo ve trozos de la biblioteca. Antes de que una respuesta te llegue, el código la comprueba:

- Cada fuente citada tiene que ser uno de los trozos que recibió el modelo.
- Un artículo que se nombra en una conclusión tiene que aparecer en el trozo que se cita para ella.
- Cada conclusión necesita una fuente y uno de los cinco estados.
- No puede aparecer ninguna expresión de la lista vetada.

Si una comprobación falla, la respuesta vuelve al modelo con el motivo. Si sigue fallando tras los reintentos, recibes un error y ninguna respuesta.

## La biblioteca

El repositorio guarda una lista de fuentes. Los textos se descargan a tu equipo cuando ejecutas `library refresh`.

La lista de [`etc/laws/ai-act/sources.yaml`](../etc/laws/ai-act/sources.yaml) tiene 51 documentos. Cincuenta se comprobaron el 7 de diciembre de 2026 y el 15 de diciembre de 2026 se añadió un borrador:

- El Reglamento consolidado con el Omnibus, y el propio Omnibus, en inglés y en español.
- Las directrices de la Comisión sobre el artículo 50, la definición de sistema de IA, las prácticas prohibidas y los modelos de IA de uso general.
- Las preguntas y respuestas de la Comisión sobre el artículo 50 y sobre la alfabetización en IA, y las preguntas frecuentes del AI Act Service Desk.
- El código de buenas prácticas sobre la transparencia del contenido generado con IA, la opinión de la Comisión sobre él y los iconos de etiquetado de la UE.
- El código de buenas prácticas de IA de uso general y la plantilla del resumen público del contenido de entrenamiento.
- La recopilación de prácticas de alfabetización en IA de la Oficina de IA.
- La decisión de la Comisión que publica la primera norma armonizada.
- Las 16 guías prácticas de AESIA, en español.

Un borrador solo puede estar en la lista si va marcado como borrador. La lista tiene uno: el borrador de adenda de la Comisión a las directrices sobre prácticas prohibidas, sobre los sistemas de IA que generan material íntimo no consentido y material de abuso sexual infantil. Está en consulta pública hasta el 8 de enero de 2027. Está en la lista porque las dos prohibiciones que explica se aplican desde el 2 de diciembre de 2026 y las directrices definitivas sobre el artículo 5 son anteriores a ellas.

El agente no trata un borrador igual que una guía definitiva. Cada trozo lleva el aviso de que el texto no es definitivo, pesa menos en la búsqueda, y su línea en las fuentes de una respuesta dice «borrador en consulta, no es definitivo». Las reglas le piden al modelo que diga que es un borrador cada vez que use uno y que nunca apoye una conclusión solo en un borrador. Cuando la Comisión adopte el texto final, la entrada se sustituye. No están en la lista el borrador de directrices de la Comisión sobre la clasificación de alto riesgo ni su borrador de guía sobre incidentes graves.

La búsqueda es por palabras sobre un archivo SQLite local, con raíces en inglés y en español. No necesita un servidor. El playbook da más peso al texto de la ley que a las guías técnicas largas, que de otro modo llenan los resultados. [`docs/sources.md`](sources.md) recoge las condiciones de reutilización de cada organismo.

Para añadir una fuente, añade una entrada a `sources.yaml` y refresca. También puedes cargar tus propias decisiones escritas con `--notes`; el agente las usa como ejemplo y siempre indica que no son ley.

## Búsqueda por significado

La búsqueda por palabras solo encuentra un pasaje si comparte palabras con la pregunta. Una pregunta que dice «transcribe» no encuentra unas directrices que dicen «herramientas de transcripción», y una pregunta en español no encuentra un pasaje que solo existe en inglés.

La búsqueda por significado cubre parte de ese hueco. Un modelo de embeddings convierte cada trozo de la biblioteca en un vector, y cada pregunta en otro. Los trozos cuyo vector queda cerca del de la pregunta salen aunque no compartan ninguna palabra con ella. Después el agente une esa lista con la de palabras mediante fusión por puestos (reciprocal rank fusion). El peso de cada fuente y el tope de cuatro trozos por fuente se aplican a la lista unida igual que a la de palabras.

El modelo corre en Ollama, en tu equipo. La llamada es HTTP a `127.0.0.1`, así que el agente no necesita ningún paquete de Python más ni ninguna clave.

Cómo se comporta:

- `library refresh` calcula los vectores después de actualizar el índice. La primera vez procesa todos los trozos, lo que tardó unos cinco minutos para 3.583 trozos en un portátil con GPU. Después solo procesa las fuentes que cambiaron. Se guardan en `var/<ley>/vectors.db`, junto al índice.
- Una búsqueda usa el significado solo si Ollama responde y todas las fuentes de la biblioteca tienen vectores del modelo configurado. Si no, usa palabras.
- Cada comando que busca imprime una línea en la salida de errores que dice qué búsqueda usó y por qué, por ejemplo `search: keywords and meaning (bge-m3)` o `search: keywords only (Ollama does not answer at http://127.0.0.1:11434)`. El examen guarda esa misma línea junto a la nota. Dos pasadas solo se pueden comparar si esa línea coincide.
- Pon `EU_AI_ACT_AGENT_EMBEDDINGS=off` para no usarla nunca, u `on` para que un comando se detenga cuando no pueda usarla.

El modelo por defecto es `bge-m3` porque es multilingüe. Se midió con las mismas preguntas un modelo solo de inglés, `nomic-embed-text`, y no encontró nada que las palabras no hubieran encontrado ya. Si ya tenías una biblioteca antes de instalar Ollama, ejecuta `library refresh` una vez para calcular los vectores.

`library check` pasa la pregunta de cada caso del examen por la búsqueda y dice si los pasajes que una respuesta correcta tiene que citar están entre los diez primeros resultados. No llama a ningún modelo y no cuesta nada. [`etc/laws/ai-act/retrieval.yaml`](../etc/laws/ai-act/retrieval.yaml) recoge lo que necesita cada caso.

```bash
bin/eu-ai-act-agent library check --detail
```

## El examen

[`etc/laws/ai-act/exam.yaml`](../etc/laws/ai-act/exam.yaml) tiene 20 casos. Las respuestas esperadas salen solo de lo que la Comisión o AESIA han contestado por escrito, o del texto del Reglamento para fechas y redacción. Dieciséis casos están en español y cuatro en inglés, porque la biblioteca tiene los dos idiomas. Dos son trampas cuya respuesta correcta es «esto no está en la biblioteca».

Un evaluador aparte compara cada respuesta con la esperada. La nota de corte es 18 de 20.

### Cómo va

La última pasada completa sacó **16 de 20**, con la búsqueda por significado activada. La anterior, solo con palabras, sacó 17. La nota de corte es 18, así que el agente todavía no aprueba su propio examen.

| Pasada | Fecha | Resultado | Notas |
|---|---|---|---|
| Primera pasada completa | 7 de diciembre de 2026 | 11 de 20 | Siete de los nueve fallos eran de esta herramienta: respuestas cortadas por un tope de salida bajo y una comprobación de citas que leía mal listas como «puntos 3 y 4». |
| Pasada completa tras los arreglos | 7 de diciembre de 2026 | 17 de 20 | Commit `701b923`. Solo palabras. Ninguna respuesta cortada ni rechazada. |
| Pasada completa con búsqueda por significado | 11 de diciembre de 2026 | 16 de 20 | Palabras y significado (`bge-m3`). Los casos 2, 6, 7 y 13 salieron incompletos. |

Las tres pasadas usaron `claude-opus-5-5` con esfuerzo `high`, contra las 50 fuentes descargadas ese día. El borrador de adenda se añadió a la biblioteca después de estas pasadas, así que ninguna lo tenía. El resultado se mueve uno o dos casos entre pasadas: dos casos que salieron incompletos en una repetición parcial anterior salieron correctos en la última.

Los tres casos fallados en la última pasada salieron incompletos, y la causa es la misma en los tres. El pasaje que los contesta está en la biblioteca y la búsqueda por palabras no lo trae:

- El caso 6 necesitaba el artículo 113 para una fecha y solo recibió el anexo III.
- El caso 7 pregunta por una herramienta que «transcribe» consultas; las directrices del artículo 50 hablan de «herramientas de transcripción».
- El caso 19 necesitaba el texto de la nueva prohibición del artículo 5 y solo recibió los considerandos que hablan de ella. Además contestó «todavía no es aplicable» para una fecha ya pasada, porque al agente no se le decía qué día era. Eso está corregido desde esa pasada.

La búsqueda por significado se añadió después de esa pasada. `library check`, que solo mira la primera búsqueda de cada caso y es más estricto que el examen, da estas cifras sobre la misma biblioteca, medidas el 10 de diciembre de 2026:

| Búsqueda | Casos con todos los pasajes entre los diez primeros | Pasajes encontrados |
|---|---|---|
| Solo palabras | 11 de 18 | 18 de 29 |
| Palabras y significado (`bge-m3`) | 12 de 18 | 21 de 29 |

El examen todavía no muestra una mejora. La pasada con búsqueda por significado sacó 16, uno menos que la anterior, y una pasada de cada lado no permite distinguir una diferencia de un caso de lo que el resultado se mueve entre pasadas. El caso 19 pasó de incompleto a correcto, porque el agente ya recibe el texto de la nueva prohibición. Los casos 2 y 13 pasaron de correctos a incompletos. En los dos, la primera búsqueda con significado trae los mismos pasajes que la de palabras o mejores (en el caso 13, el artículo sobre los representantes autorizados sale segundo), así que esos dos fallos no vienen de la búsqueda.

Con el significado la búsqueda ya trae el texto de la nueva prohibición del artículo 5 (caso 19) y la entrada del anexo III sobre la administración de justicia (caso 6). Siguen sin salir tres tipos de pasaje:

- El artículo 113, en los casos 6 y 19. Esas preguntas no hablan de fechas, así que ninguna de las dos búsquedas tiene motivo para traer el artículo que las fija.
- Los dos pasajes sobre transcripción de las directrices del artículo 50 (caso 7). En la lista unida el primero sube del puesto 516 al 55, más cerca pero todavía lejos de los diez primeros.
- La respuesta de la Comisión de que no hace falta un «AI officer» (caso 2), que sube del puesto 127 al 14, justo fuera.

La búsqueda sigue siendo la contribución más útil que puede recibir este proyecto. [CONTRIBUTING.md](../CONTRIBUTING.md) dice por dónde empezar.

Pasa el examen tú antes de apoyarte en el agente, y vuelve a pasarlo cada vez que cambies las fuentes, el playbook o el modelo.

## Ajustes

El agente lee sus ajustes del entorno. [`etc/environment.example`](../etc/environment.example) los enumera.

| Variable | Valor por defecto | Qué fija |
|---|---|---|
| `ANTHROPIC_API_KEY` | ninguno | Las credenciales de la API de Claude. No hace falta después de `ant auth login`. |
| `ANTHROPIC_BASE_URL` | ninguno | Tu propia pasarela, si usas una. |
| `EU_AI_ACT_AGENT_MODEL` | `claude-opus-5-5` | El modelo que contesta y redacta. |
| `EU_AI_ACT_AGENT_GRADER_MODEL` | el mismo | El modelo que puntúa el examen. |
| `EU_AI_ACT_AGENT_EFFORT` | `high` | El esfuerzo de razonamiento: `low`, `medium`, `high`, `xhigh`, `max`, o vacío para el del modelo. |
| `EU_AI_ACT_AGENT_FALLBACKS` | `default` | Si el modelo rechaza una petición, se reintenta en su modelo de reserva. Pon `off` detrás de una pasarela o de una plataforma en la nube que no acepte el parámetro. |
| `EU_AI_ACT_AGENT_VAR` | `./var` | Dónde viven las descargas, el índice, los vectores, los resultados del examen y los borradores. |
| `EU_AI_ACT_AGENT_EMBEDDINGS` | `auto` | La búsqueda por significado. `auto` la usa si Ollama responde y los vectores existen, `on` detiene el comando que no pueda usarla, `off` no consulta nunca a Ollama. |
| `EU_AI_ACT_AGENT_EMBED_MODEL` | `bge-m3` | El modelo de embeddings en Ollama. Si lo cambias, el siguiente refresco vuelve a procesar toda la biblioteca. |
| `EU_AI_ACT_AGENT_OLLAMA_URL` | `http://127.0.0.1:11434` | Dónde escucha Ollama. |

El uso del modelo lo pagas tú. Un `ask` hace entre una y tres llamadas al modelo. Un informe hace una o dos llamadas más grandes. Un examen completo hace hasta 60 llamadas al agente y 20 al evaluador.

## Tus datos

Tu pregunta, las notas de la empresa y los trozos de la biblioteca viajan al proveedor de modelo que hayas configurado. No sale nada más de tu equipo, y el proyecto no tiene telemetría.

La búsqueda por significado envía a Ollama el texto de la biblioteca, tus preguntas y los primeros 480 caracteres de las notas de la empresa. Con la dirección por defecto, Ollama es un programa de tu propio equipo y no sale nada nuevo de él. Si pones en `EU_AI_ACT_AGENT_OLLAMA_URL` la dirección de otro equipo, ese texto viaja allí. La comprobación de datos personales se hace antes de enviar nada.

El agente se niega a arrancar si una pregunta o un archivo de notas lleva un correo electrónico, un teléfono, un DNI o NIE, o un IBAN. Necesita datos de la empresa y de sus herramientas, nunca de personas. La comprobación prefiere pasarse de estricta: una cifra de nueve dígitos que empiece por 6, 7, 8 o 9 puede activarla, y se arregla escribiendo la frase de otra forma.

Los borradores de informe se guardan en `var/`, que git ignora.

## Riesgos asumidos

Si tu organización ha decidido por escrito asumir un riesgo, anótalo en `etc/accepted-risks.yaml` (mira el [ejemplo](../etc/accepted-risks.example.yaml)) y pasa `--org <clave>`. El agente presenta entonces ese tema como riesgo asumido, con su fecha, y no lo vuelve a discutir.

## Límites

- La biblioteca es una foto de un día. Las guías cambian, así que refresca a menudo y lee los avisos que imprime el refresco.
- La búsqueda por palabras falla con una pregunta formulada de manera muy distinta al texto. La búsqueda por significado recupera algunos de esos pasajes, no todos. El agente también puede pedir hasta tres búsquedas más por pregunta, y el examen mide cuántas veces sigue fallando.
- Con el ajuste por defecto, la misma pregunta puede traer trozos distintos en un equipo con Ollama y en otro sin él. La línea que imprime cada comando dice qué búsqueda usó.
- Solo se indexan inglés y español.
- La parte nacional cubre solo España, con las guías de AESIA. España no tenía una ley nacional de IA en vigor cuando se comprobó la lista.
- El agente señala los cruces con el RGPD y con otras leyes. No los analiza.

## Otras leyes

Cada ley vive en su propia carpeta dentro de `etc/laws/`, con su lista de fuentes, su playbook y su examen. Una segunda ley, por ejemplo las directrices de protección de datos del Comité Europeo de Protección de Datos, sería una carpeta nueva con su propio examen de casos contestados oficialmente. Todavía no existe ninguna.

## Estructura del repositorio

```
bin/    lanzadores para Linux, macOS y Windows
docs/   este README y las condiciones de reutilización de las fuentes
etc/    ajustes: la lista de fuentes, el playbook y el examen de cada ley
src/    el agente
test/   pruebas; no necesitan red ni modelo
var/    estado local, se crea al primer uso y git lo ignora
```

## Desarrollo

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

Lee [CONTRIBUTING.md](../CONTRIBUTING.md) antes de proponer una fuente o un caso de examen.

## Autor

👤 **cryptoblinx**

* GitHub: [@cryptoblinx](https://github.com/cryptoblinx)

## 🤝 Contribuir

Las contribuciones, los avisos de fallos y las propuestas son bienvenidos.<br />Mira la [página de incidencias](https://github.com/cryptoblinx/eu-ai-act-agent/issues) y lee [CONTRIBUTING.md](../CONTRIBUTING.md) antes de proponer una fuente o un caso de examen.

## Apoya el proyecto

Dale una ⭐️ si te ha servido.

## 📝 Licencia

Copyright © 2026 [cryptoblinx](https://github.com/cryptoblinx).<br />
Este proyecto se publica con licencia [AGPL-3.0](../LICENSE). Puedes usarlo, cambiarlo y compartirlo; si ofreces una versión modificada como servicio para otros, tienes que publicar tus cambios con la misma licencia.

Los textos oficiales pertenecen a los organismos que los publican y no forman parte de este repositorio. Sus condiciones de reutilización están en [`docs/sources.md`](sources.md).

***
_Este README sigue el formato de [readme-md-generator](https://github.com/kefranabg/readme-md-generator)_
