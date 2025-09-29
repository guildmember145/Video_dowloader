⬇️ Descargador de Videos Pro (PyQt6 + yt-dlp)

Una interfaz gráfica de usuario (GUI) profesional y robusta, construida con PyQt6 y potenciada por yt-dlp, para descargar videos y audios de múltiples plataformas de manera eficiente, sin congelar la interfaz y con control total sobre los formatos y las pistas de audio.

✨ Características Principales

    Descarga Multihilo (Threading): La interfaz permanece completamente funcional y reactiva durante la descarga y el post-procesamiento (fusión/conversión), gracias al uso de QThread.

    Selección Avanzada de Formatos: Permite elegir entre diversos formatos de video (incluyendo la mejor calidad separada V+A) y ofrece la opción de descargar solo audio y convertirlo a MP3.

    Selección de Pistas de Audio por Idioma: Identifica y permite seleccionar específicamente pistas de audio por idioma (ej., Español, Inglés, etc.) en videos multilingües.

    Indicadores de Eventos: Muestra el progreso en tiempo real (QProgressBar), la velocidad y el tiempo restante (ETA), y registra un historial detallado de eventos en el log.

    Soporte Extenso: Compatible con miles de sitios web gracias al poder de yt-dlp.

🛠️ Instalación

1. Requisitos

Necesitas tener Python 3.8 o superior instalado en tu sistema.

2. Dependencias Python

Todas las bibliotecas necesarias se pueden instalar a través de pip en un solo comando:
Bash

pip install PyQt6 yt-dlp imageio-ffmpeg

Dependencia	Propósito
PyQt6	La biblioteca para construir la interfaz gráfica (GUI).
yt-dlp	El motor de descarga real, robusto y compatible con múltiples sitios.
imageio-ffmpeg	Proporciona el binario FFmpeg, esencial para la fusión de video/audio de alta calidad y la conversión a MP3.

3. Código Fuente

Guarda el código completo de la aplicación en un archivo llamado descargador_pro.py.

🚀 Uso

1. Ejecución del Programa

Simplemente ejecuta el script desde la terminal:
Bash

python descargador_pro.py

2. Advertencia Inicial sobre FFmpeg

Al iniciar, si FFmpeg no se encuentra, verás una advertencia. Aunque la aplicación funcionará, ciertas funcionalidades críticas (fusión de formatos de video/audio y extracción a MP3) estarán limitadas. La instalación de imageio-ffmpeg debe resolver esto automáticamente.

3. Pasos para Descargar

    Introduce la URL: Pega la URL del video (ej. YouTube) en el campo "1. URL del Video".

    Obtener Información: Haz clic en "Obtener Información". La aplicación consultará los formatos en segundo plano y poblará la sección "2. Información del Video" con el título y la duración.

    Configurar Formato (Punto Crítico):

        Video: Selecciona la resolución deseada. La opción "Mejor calidad" es la recomendada, ya que fusionará la mejor pista de video y la mejor pista de audio.

        Audio (Pista): Si el video contiene múltiples idiomas, aquí verás las opciones claramente etiquetadas (ej., ES - Audio (192kbps)). Selecciona la pista de audio deseada.

        Solo Audio: Marca la casilla "Descargar solo Audio (Convertir a MP3)" si solo quieres la pista de audio.

    Iniciar Descarga: Haz clic en "INICIAR DESCARGA".

    Monitoreo de Eventos: El progreso se actualizará en tiempo real en la barra de progreso y el "Registro de Actividad" te notificará cuando la descarga esté completa o si está en fase de post-procesamiento (fusión/conversión).

🛑 Cancelación y Estado

    CANCELAR: El botón "CANCELAR" detiene la descarga en curso de forma segura, respetando la operación del multihilo.

    Estado de la Barra: La barra de progreso mostrará el porcentaje de descarga de datos. Una vez que llega al 100%, el mensaje cambiará a "Procesando/Fusionando archivo..." hasta que el archivo final esté listo.

    Cierre Seguro: Si intentas cerrar la ventana mientras hay una descarga activa, se te pedirá confirmación para asegurar que no se pierdan datos.

