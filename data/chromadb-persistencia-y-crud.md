# Apuntes: ChromaDB, persistencia y operaciones CRUD

## Por qué la persistencia
Los embeddings, es decir los vectores que representan el significado del texto, son volátiles si solo viven en la memoria RAM. En una aplicación real, el conocimiento del sistema tiene que sobrevivir al reinicio del servidor y poder actualizarse sin reindexar todo desde cero. Para eso se usa una base de datos vectorial con persistencia, y la opción más simple para empezar es ChromaDB.

## ChromaDB local
ChromaDB es una base de datos vectorial de código abierto diseñada para ser simple. En desarrollo, o en aplicaciones de escritorio y privadas, su modo local persistente es ideal por varias razones:
- No requiere levantar un contenedor Docker complejo, al menos por defecto.
- Guarda los datos en archivos dentro de una carpeta que se elige, por ejemplo ./vectorstore.
- Permite operaciones CRUD, es decir crear, leer, actualizar y borrar, sobre el conocimiento del agente.

Para activar la persistencia hay que inicializar el cliente con una ruta de disco, con la clase PersistentClient. Si en cambio se usa un cliente en memoria, todo se pierde al cerrar el script. Los vectores se guardan dentro de una colección, que es el equivalente a una tabla, y en cada colección se puede configurar la métrica de distancia, que normalmente es el coseno.

## Operaciones CRUD en el espacio vectorial
A diferencia de una base de datos SQL tradicional, el CRUD en una base vectorial tiene matices importantes.

Create. Al añadir información no solo se guarda el texto, sino también su vector asociado. Si el texto cambia, el vector debe recalcularse. La mejor práctica es usar upsert: si el ID ya existe, actualiza el registro; si no existe, lo crea. Esto evita duplicados cuando se vuelve a cargar el mismo documento.

Read. Existen dos formas de leer, y no hacen lo mismo:
- get busca por IDs exactos o por filtros de metadatos, como un SELECT tradicional. No calcula ninguna similitud.
- query busca por similitud semántica. Recibe uno o más textos o vectores de consulta y devuelve los registros más cercanos, junto con sus distancias. Es el corazón de RAG.

Update. Actualiza los metadatos o el documento. Si cambia el texto, dispara una nueva vectorización, porque el vector viejo ya no representa el contenido.

Delete. Elimina los vectores que ya no son relevantes para el contexto, por ejemplo los fragmentos de un documento que se borró de la carpeta de datos. Se puede borrar por ID o por un filtro de metadatos, como todos los fragmentos de una misma fuente.

## El rol de los metadatos
Los metadatos son etiquetas que se adjuntan a cada vector. Un ejemplo sencillo es un diccionario con autor, fecha y fuente. Son cruciales por dos motivos:
- Permiten filtrar los resultados antes de la búsqueda vectorial, por ejemplo limitando la consulta a un solo archivo o a una categoría.
- Permiten rastrear el origen de la información que usa el modelo de lenguaje, lo que hace posible citar las fuentes en la respuesta.

Conviene guardar siempre al menos la fuente de cada fragmento y su posición dentro del documento, y mantener los nombres de los campos iguales en todos los documentos. Un metadato que en un archivo se llama source y en otro se llama origen rompe cualquier filtro, porque la base los trata como campos distintos. Los valores de los metadatos deben ser simples: texto, números o booleanos.

## Distancia y similitud
Cuando una colección se crea con la métrica coseno, el resultado de query devuelve una distancia, no una similitud. La distancia coseno es 1 menos la similitud coseno, así que un valor cercano a 0 indica un fragmento muy parecido a la consulta. Para mostrar un puntaje más intuitivo se convierte con la cuenta inversa, y así los fragmentos más relevantes quedan con los valores más altos. Mezclar las dos escalas sin convertir es una fuente típica de confusión al ordenar resultados.

## Errores comunes
1. ID no determinista. Usar IDs aleatorios hace imposible un update eficiente, porque no hay forma de saber qué registro corresponde a qué fragmento. Se recomienda usar hashes del contenido o IDs estructurados, por ejemplo el nombre del archivo más el número de fragmento.
2. Desajuste de embeddings. Intentar consultar una base local con un modelo de embeddings diferente al que se usó para crearla. Los vectores viven en espacios distintos y los resultados son ruido aleatorio. Una defensa útil es guardar en la colección el nombre del modelo de embeddings y verificarlo al abrirla.
3. Ignorar la persistencia. No inicializar el cliente con una ruta de disco, y perder todos los datos al cerrar el script.

## Buenas prácticas de ciclo de vida
Antes de indexar, el script debería verificar si la colección ya tiene contenido, para no volver a calcular todos los vectores cada vez que se ejecuta. Eso ahorra tiempo y, cuando los embeddings se piden a una API, también costo. Para forzar una reindexación completa conviene ofrecer una opción explícita, y hacerla de forma segura: primero se calculan los vectores nuevos y recién después se reemplaza lo anterior, de modo que un error a mitad de camino no deje la base vacía.

Con IDs deterministas, volver a cargar el mismo conjunto de documentos no genera duplicados, y cambiar un solo archivo permite actualizar solo sus fragmentos. Esa es la diferencia entre una base que se usa en un prototipo y una que se puede mantener en el tiempo.
