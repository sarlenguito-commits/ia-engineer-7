# Apuntes: RAG, grounding y top_k

## La arquitectura RAG completa
RAG significa Retrieval-Augmented Generation, o generación aumentada por recuperación. Un sistema RAG de punta a punta recibe una consulta del usuario, busca la información relevante en una base vectorial ya poblada y genera una respuesta que usa exclusivamente esa información. Tiene tres piezas:
1. Módulo de ingesta: toma un conjunto de documentos, los fragmenta con RecursiveCharacterTextSplitter y los persiste en una colección de la base vectorial.
2. Capa de recuperación, o retriever: convierte la pregunta del usuario en un embedding y recupera los fragmentos más relevantes.
3. Generación grounded: una cadena de LangChain con LCEL que recibe los fragmentos recuperados y la pregunta, y genera la respuesta.

Una regla básica es usar el mismo modelo de embeddings para indexar y para consultar, y la misma métrica de distancia.

## Qué significa grounding
Grounding quiere decir que la respuesta está anclada en el contexto recuperado y no en lo que el modelo recuerda de su entrenamiento. Sin esa restricción, un modelo de lenguaje contesta con seguridad cosas que no están en los documentos, y eso es una alucinación. En un sistema RAG la información correcta es la que figura en las fuentes, aunque el modelo conozca otra versión.

Para lograrlo se diseña un prompt de sistema que actúe como un filtro de veracidad. La idea es indicar al modelo que es un asistente técnico, que debe responder solo basándose en el CONTEXTO proporcionado y que, si la respuesta no está allí, tiene que decir que no tiene acceso a esa información. En la práctica se fija una frase exacta de abstención, por ejemplo "No lo sé", para que el sistema pueda reconocerla de forma automática.

## El contexto y las fuentes
Los fragmentos recuperados se insertan en el prompt numerados y con el nombre de su fuente. Eso permite que el modelo cite de dónde sacó cada afirmación. La respuesta se acompaña de referencias, y cada referencia indica la fuente y un fragmento textual del contexto que respalda lo dicho.

Una validación posterior puede comprobar que cada referencia sea real: que la fuente citada esté entre los fragmentos recuperados y que la cita aparezca dentro del texto de esa fuente. Si el modelo inventa una fuente o una frase, la respuesta se rechaza y se reintenta.

## Validar la salida con un esquema
La salida del sistema tiene que ser estructurada para garantizar la trazabilidad de las fuentes. Para eso se define un modelo Pydantic que incluya el texto de la respuesta y la lista de referencias, y se usa un PydanticOutputParser al final de la cadena. El parser convierte el texto del modelo en un objeto validado y lanza un error claro si el formato es incorrecto.

Se pueden agregar reglas cruzadas. Una respuesta de abstención no debería traer referencias, y una respuesta con contenido debería traer al menos una. También conviene fijar límites, como un máximo de referencias y un largo máximo de la respuesta, para que un modelo que se desborda no produzca un resultado inmanejable.

## El valor de top_k
El parámetro top_k indica cuántos fragmentos se recuperan para armar el contexto. El error del contexto infinito consiste en pasar demasiados fragmentos al modelo. Intentar enviar 50 fragmentos causa errores de límite de tokens o una degradación de la atención del modelo, un fenómeno conocido como Lost in the Middle: la información que queda en el medio de un contexto muy largo se pierde con más facilidad que la del principio y la del final.

Se recomienda mantener un top_k de entre 3 y 5. Un valor demasiado bajo puede dejar afuera el fragmento que contiene la respuesta, mientras que uno demasiado alto agrega ruido, aumenta el costo y confunde al modelo.

## Persistencia y arranque
Un script de RAG debería verificar si la base vectorial ya existe antes de volver a indexar todo. Así se optimiza el tiempo y el costo de ejecución. Además, el trabajo pesado del arranque, como cargar el modelo de embeddings, conviene hacerlo en un hilo aparte para no bloquear el event loop cuando la aplicación es asíncrona.

La función principal, por ejemplo get_rag_response, debe ser asíncrona. Hace la búsqueda de similitud, construye el prompt con los fragmentos recuperados, llama al modelo de lenguaje de forma asíncrona y parsea la respuesta a un modelo Pydantic con el texto y las referencias. También es útil medir y registrar cuánto tarda la recuperación y cuánto tarda el modelo, para saber dónde está el cuello de botella.

## Probar el sistema
Un sistema RAG se prueba al menos con dos tipos de pregunta. La primera es una pregunta cuya respuesta sí está en los documentos, y se verifica que la respuesta sea correcta y que cite fuentes reales. La segunda es una pregunta trampa, cuya respuesta no está en los documentos, y se verifica que el modelo no alucine y responda con la frase de abstención.

Las preguntas trampa pueden ser de dos clases: una del mismo tema que los documentos pero sobre un dato que no figura, y otra de un tema totalmente ajeno. En ambos casos la similitud de los fragmentos recuperados suele ser baja, y esa señal se puede medir para decidir cuándo conviene abstenerse sin llamar al modelo.

Las credenciales se manejan con variables de entorno y un archivo .env que no se sube al repositorio. Los tests deben poder correr sin claves, usando modelos y embeddings simulados, y dejar claro en la documentación qué se probó con servicios reales y qué no.

## Síntesis
Un buen RAG combina una ingesta cuidadosa, una recuperación con un top_k acotado, un prompt que obliga a responder solo con el contexto y una validación estricta de la salida. La combinación reduce las alucinaciones, hace visibles las fuentes y permite comprobar con pruebas concretas que el sistema se comporta bien cuando la respuesta no está en los documentos.
