import sys
import os
import re
import time
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple, cast
from urllib.parse import urlparse
from dataclasses import dataclass
from enum import Enum
import shutil

# --- Configuración Inicial ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Dependencias PyQt6
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QProgressBar, QTextEdit,
    QComboBox, QCheckBox, QFileDialog, QMessageBox, QStatusBar,
    QGroupBox, QSpinBox, QScrollBar
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, pyqtSlot, QTimer
from PyQt6.QtGui import QFont, QCloseEvent

# Dependencias yt-dlp
try:
    import yt_dlp
    import imageio_ffmpeg
    from yt_dlp.utils import DownloadError, ExtractorError
except ImportError:
    print("Error: Asegúrate de instalar 'yt-dlp' y 'imageio-ffmpeg' (pip install yt-dlp imageio-ffmpeg).")
    sys.exit(1)

# --- Dependencia FFMPEG ---
try:
    FFMPEG_BINARIO: Optional[str] = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG_BINARIO = shutil.which('ffmpeg')
    if not FFMPEG_BINARIO:
        logger.warning("FFmpeg no encontrado. Funcionalidad de fusión/conversión limitada.")

# --- Modelos de Datos ---

class EstadoDescarga(Enum):
    """Define los estados posibles de la aplicación."""
    INACTIVO = "inactivo"
    OBTENIENDO_INFO = "obteniendo_info"
    DESCARGANDO = "descargando"
    COMPLETADO = "completado"
    FALLIDO = "fallido"
    CANCELADO = "cancelado"

@dataclass(frozen=True)
class FormatoVideo:
    """Modelo para representar un formato de video."""
    id_formato: str
    resolucion: str
    extension: str
    es_combinado: bool = False

    def __str__(self) -> str:
        tipo_str = " [V+A]" if self.es_combinado else ""
        return f"{self.resolucion} ({self.extension}){tipo_str}"

@dataclass(frozen=True)
class PistaAudio:
    """Modelo para representar una pista de audio separada."""
    id_formato: str
    calidad: str
    extension: str
    bitrate: Optional[int] = None

    def __str__(self) -> str:
        bitrate_str = f" {self.bitrate}kbps" if self.bitrate else ''
        return f"{self.calidad}{bitrate_str} ({self.extension})"

@dataclass(frozen=True)
class ConfiguracionDescarga:
    """Almacena la configuración necesaria para la descarga."""
    url: str
    ruta_salida: str
    seleccion_formato: str
    solo_audio: bool
    seleccion_audio: str
    calidad_audio: int

    def validar(self) -> None:
        """Valida la URL y la ruta de salida."""
        if not self.url or not GestorSeguridad.validar_url(self.url):
            raise ValueError("URL inválida o vacía.")
        if not os.path.exists(self.ruta_salida):
            try:
                os.makedirs(self.ruta_salida, exist_ok=True)
            except Exception:
                raise ValueError("No se puede crear la ruta de salida. Verifica los permisos.")

# --- Utilidades y Seguridad ---

class GestorSeguridad:
    """Métodos estáticos para validación y saneamiento."""
    ESQUEMAS_PERMITIDOS: frozenset[str] = frozenset({"http", "https"})
    CARACTERES_INVALIDOS: str = '<>:"/\\|?*'

    @staticmethod
    def validar_url(url: str) -> bool:
        """Valida el esquema y la estructura básica de la URL."""
        try:
            parseado = urlparse(url)
            return parseado.scheme in GestorSeguridad.ESQUEMAS_PERMITIDOS and bool(parseado.netloc)
        except Exception:
            return False

    @staticmethod
    def sanear_nombre_archivo(nombre_archivo: str) -> str:
        """Elimina caracteres inválidos para nombres de archivo."""
        saneado = nombre_archivo.strip('. ')
        for caracter in GestorSeguridad.CARACTERES_INVALIDOS:
            saneado = saneado.replace(caracter, '_')
        return saneado[:200] or "descarga"

# --- Lógica de Descarga (yt-dlp) ---

class DescargadorVideo:
    """Encapsula la lógica de interacción con la biblioteca yt-dlp."""
    def __init__(self) -> None:
        self._cancelado: bool = False
        self._info_cache: Dict[str, Dict[str, Any]] = {}

    def obtener_info_video(self, url: str) -> Dict[str, Any]:
        """Obtiene información, formatea formatos de video/audio y cachea el resultado."""
        if url in self._info_cache:
            return self._info_cache[url]

        opciones_ydl: Dict[str, Any] = {'quiet': True, 'no_warnings': True, 'skip_download': True}

        try:
            with yt_dlp.YoutubeDL(cast(Dict[str, Any], opciones_ydl)) as ydl:
                info: Dict[str, Any] = cast(Dict[str, Any], ydl.extract_info(url, download=False))
                resultado = self._parsear_info_video(info)
                self._info_cache[url] = resultado
                return resultado
        except ExtractorError as e:
            error_msg = str(e)
            if "Requested format is not available" in error_msg:
                raise ValueError("Error de formato (yt-dlp). Intenta actualizar la biblioteca.")
            raise ValueError(f"No se pudo obtener información: {error_msg}")
        except Exception as e:
            raise ValueError(f"Error general al extraer info: {str(e)}")

    def _parsear_info_video(self, info: Dict[str, Any]) -> Dict[str, Any]:
        """
        [CORRECCIÓN CLAVE] Procesa el diccionario de info de yt-dlp para extraer formatos usables, 
        priorizando el idioma en el audio para la selección correcta.
        """
        formatos_video: List[FormatoVideo] = []
        pistas_audio: List[PistaAudio] = []
        
        if not info.get('formats'):
            raise ValueError("No se encontraron formatos disponibles.")

        # Conjuntos para asegurar que no se repitan resoluciones de video o formatos de audio
        resoluciones_vistas: set[int] = set()
        audio_ids_vistos: set[str] = set()

        for formato in info.get('formats', []):
            vcodec = formato.get('vcodec')
            acodec = formato.get('acodec')
            
            # --- 1. Formatos de Video (incluye video+audio y solo video) ---
            if vcodec and vcodec != 'none':
                altura: Optional[int] = formato.get('height')
                if altura and altura not in resoluciones_vistas:
                    formato_video = FormatoVideo(
                        id_formato=formato.get('format_id', ''),
                        resolucion=f"{altura}p",
                        extension=formato.get('ext', 'unknown'),
                        es_combinado=acodec and acodec != 'none'
                    )
                    formatos_video.append(formato_video)
                    resoluciones_vistas.add(altura)
            
            # --- 2. Pistas de Solo Audio (Priorizando idioma) ---
            elif acodec and acodec != 'none' and (not vcodec or vcodec == 'none'):
                
                format_id = formato.get('format_id', '')
                if not format_id or format_id in audio_ids_vistos:
                    continue
                
                # Obtener información de idioma y bitrate
                lang_code = formato.get('language')
                format_note = formato.get('format_note', '')
                abr: Optional[float] = formato.get('abr') or formato.get('tbr')
                
                # 1. Determinar el nombre de la calidad (display name)
                calidad_display = ""
                
                # Opción A: Usar idioma (si está disponible y no es 'und' = undetermined)
                if lang_code and lang_code != 'und':
                    # capitalize() para un formato más legible (ej. 'es' -> 'ES - Audio')
                    calidad_display += f"{lang_code.upper()} - Audio"
                
                # Opción B: Usar la nota del formato (si no hay idioma)
                elif format_note:
                    calidad_display += format_note
                
                # Opción C: Etiqueta genérica si no hay idioma ni nota
                else:
                    calidad_display += "Audio Desconocido"

                # 2. Añadir Bitrate
                if abr:
                    calidad_display += f" ({int(abr)}kbps)"
                
                pista_audio = PistaAudio(
                    id_formato=format_id,
                    calidad=calidad_display,
                    extension=formato.get('ext', 'unknown'),
                    bitrate=int(abr) if abr else None
                )
                pistas_audio.append(pista_audio)
                audio_ids_vistos.add(format_id)

        # Ordenar: video por resolución (descendente), audio por bitrate (descendente)
        formatos_video.sort(key=lambda x: int(re.findall(r'\d+', x.resolucion)[0]) if re.findall(r'\d+', x.resolucion) else 0, reverse=True)
        pistas_audio.sort(key=lambda x: x.bitrate or 0, reverse=True)

        return {
            'titulo': info.get('title', 'Título Desconocido'),
            'duracion': info.get('duration', 0),
            'formatos_video': formatos_video,
            'pistas_audio': pistas_audio,
        }

    def descargar(self, configuracion: ConfiguracionDescarga, callback_progreso=None) -> bool:
        """Ejecuta la descarga del video/audio con la configuración final."""
        configuracion.validar()
        self._cancelado = False
        
        opciones_ydl: Dict[str, Any] = self._construir_opciones_ydl(configuracion, callback_progreso)
        
        try:
            with yt_dlp.YoutubeDL(cast(Dict[str, Any], opciones_ydl)) as ydl:
                ydl.download([configuracion.url])
            
            return not self._cancelado
            
        except DownloadError as e:
            if "Download cancelled by user" in str(e): return False
            raise ValueError(f"Error en la descarga: {str(e)}")
        except Exception as e:
            raise ValueError(f"Error general en la descarga: {str(e)}")

    def _construir_opciones_ydl(self, config: ConfiguracionDescarga, callback_progreso) -> Dict[str, Any]:
        """Crea el diccionario de opciones para yt-dlp."""
        outtmpl = os.path.join(
            config.ruta_salida,
            f"{GestorSeguridad.sanear_nombre_archivo('%(title)s')}.%(ext)s"
        )

        opciones: Dict[str, Any] = {
            'outtmpl': outtmpl,
            'restrictfilenames': True,
            'merge_output_format': 'mp4',
            'force_overwrites': True,
            'ffmpeg_location': FFMPEG_BINARIO if FFMPEG_BINARIO else None,
            'progress_hooks': [self._crear_hook_progreso(callback_progreso)] if callback_progreso else []
        }

        if config.solo_audio:
            # Configuración para solo audio (MP3)
            opciones.update({
                'format': 'bestaudio',
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3', 
                    'preferredquality': str(config.calidad_audio),
                }],
                'outtmpl': outtmpl.replace('.%(ext)s', '.mp3')
            })
        else:
            # Configuración para video + audio
            if config.seleccion_formato == "mejor" and config.seleccion_audio == "mejor":
                opciones['format'] = 'bestvideo*+bestaudio/best' 
            else: 
                v_format = 'bestvideo*' if config.seleccion_formato == 'mejor' else config.seleccion_formato
                a_format = 'bestaudio' if config.seleccion_audio == 'mejor' else config.seleccion_audio
                opciones['format'] = f'{v_format}+{a_format}'

        return opciones

    def _crear_hook_progreso(self, callback):
        """Hook para reportar el progreso de la descarga a la UI. Corre en el hilo Worker."""
        def hook(datos: Dict[str, Any]):
            if self._cancelado:
                from yt_dlp.utils import DownloadError
                raise DownloadError("Descarga cancelada por el usuario")
            callback(datos) 
        return hook

    def cancelar(self) -> None:
        """Marca la descarga actual para su cancelación."""
        self._cancelado = True

# --- Workers para Hilos (Threading) ---

class InfoWorker(QThread):
    """Hilo para obtener la información del video."""
    resultado = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, url: str, descargador: DescargadorVideo):
        super().__init__()
        self.url = url
        self.descargador = descargador

    def run(self):
        try:
            info = self.descargador.obtener_info_video(self.url)
            self.resultado.emit(info)
        except ValueError as e:
            self.error.emit(str(e))
        except Exception as e:
            self.error.emit(f"Error inesperado: {str(e)}")

class DescargaWorker(QThread):
    """Hilo para ejecutar la descarga de yt-dlp."""
    progreso_actualizado = pyqtSignal(dict)
    finalizado = pyqtSignal(bool, str)
    error = pyqtSignal(str)

    def __init__(self, configuracion: ConfiguracionDescarga, descargador: DescargadorVideo):
        super().__init__()
        self.configuracion = configuracion
        self.descargador = descargador

    def run(self):
        try:
            exito = self.descargador.descargar(self.configuracion, self._callback_progreso)
            mensaje = "Descarga completada exitosamente" if exito else "Descarga cancelada"
            self.finalizado.emit(exito, mensaje)
        except ValueError as e:
            self.error.emit(str(e))
        except Exception as e:
            self.error.emit(f"Error inesperado en la descarga: {str(e)}")

    def _callback_progreso(self, datos: Dict[str, Any]):
        """Emite la señal al hilo principal."""
        self.progreso_actualizado.emit(datos)

    def cancelar(self):
        self.descargador.cancelar()

# --- Interfaz Principal (PyQt6) ---

class MainWindow(QMainWindow):
    """Clase principal de la aplicación con la interfaz gráfica."""
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Descargador de Videos Pro (yt-dlp + PyQt6)")
        self.resize(1000, 700)
        self.descargador = DescargadorVideo()
        self.info_video: Optional[Dict[str, Any]] = None
        self.worker: Optional[QThread] = None
        self.estado_actual = EstadoDescarga.INACTIVO
        self._is_processing: bool = False # Bandera para gestionar el log del estado 'finished'

        self._crear_widgets()
        self._conectar_senales()
        self._aplicar_estilos()
        self._actualizar_estado_ui(EstadoDescarga.INACTIVO)
        
        QTimer.singleShot(100, lambda: self._actualizar_estado_ui(EstadoDescarga.INACTIVO))

    def _crear_widgets(self):
        """Define y organiza todos los componentes de la UI."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        
        # --- Grupo 1: URL ---
        url_group = QGroupBox("1. URL del Video")
        url_layout = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Pega aquí la URL (ej. YouTube)")
        self.boton_info = QPushButton("Obtener Información")
        url_layout.addWidget(self.url_input)
        url_layout.addWidget(self.boton_info)
        url_group.setLayout(url_layout)
        layout.addWidget(url_group)

        # --- Grupo 2: Información ---
        self.info_group = QGroupBox("2. Información del Video")
        info_layout = QVBoxLayout()
        self.info_label = QLabel("No hay video cargado")
        self.info_label.setWordWrap(True)
        info_layout.addWidget(self.info_label)
        self.info_group.setLayout(info_layout)
        layout.addWidget(self.info_group)

        # --- Grupo 3: Configuración ---
        config_group = QGroupBox("3. Configuración de Formato y Salida")
        config_layout = QVBoxLayout()

        # Directorio de salida
        salida_layout = QHBoxLayout()
        salida_layout.addWidget(QLabel("Ruta:"))
        self.salida_input = QLineEdit(str(Path.home() / "Downloads" / "Videos_Descargados"))
        self.boton_examinar = QPushButton("Explorar")
        salida_layout.addWidget(self.salida_input)
        salida_layout.addWidget(self.boton_examinar)
        config_layout.addLayout(salida_layout)

        # Opciones de formato
        opciones_layout = QHBoxLayout()
        
        self.formato_combo = QComboBox()
        opciones_layout.addLayout(self._crear_layout_formato("Video:", self.formato_combo))
        
        self.audio_combo = QComboBox()
        opciones_layout.addLayout(self._crear_layout_formato("Audio (Pista):", self.audio_combo))
        
        # Opciones de audio (MP3)
        calidad_layout = QHBoxLayout()
        calidad_layout.addWidget(QLabel("Calidad MP3:"))
        self.calidad_spin = QSpinBox()
        self.calidad_spin.setRange(64, 320)
        self.calidad_spin.setValue(192)
        self.calidad_spin.setSuffix(" kbps")
        calidad_layout.addWidget(self.calidad_spin)
        calidad_layout.addStretch()
        
        config_layout.addLayout(opciones_layout)
        config_layout.addLayout(calidad_layout)
        
        self.solo_audio_check = QCheckBox("Descargar solo Audio (Convertir a MP3)")
        config_layout.addWidget(self.solo_audio_check)
        
        config_group.setLayout(config_layout)
        layout.addWidget(config_group)

        # --- Grupo 4: Progreso y Controles ---
        self.progreso_bar = QProgressBar()
        self.progreso_bar.setTextVisible(True)
        self.progreso_bar.setVisible(False)
        self.progreso_label = QLabel("")
        self.progreso_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        botones_layout = QHBoxLayout()
        self.boton_descargar = QPushButton("INICIAR DESCARGA")
        self.boton_cancelar = QPushButton("CANCELAR")
        self.boton_limpiar_log = QPushButton("Limpiar Log")
        
        botones_layout.addWidget(self.boton_descargar)
        botones_layout.addWidget(self.boton_cancelar)
        botones_layout.addStretch()
        botones_layout.addWidget(self.boton_limpiar_log)
        
        layout.addWidget(self.progreso_bar)
        layout.addWidget(self.progreso_label)
        layout.addLayout(botones_layout)

        # --- Grupo 5: Log ---
        log_group = QGroupBox("Registro de Actividad")
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumHeight(100)
        log_group.setLayout(QVBoxLayout(self.log_text))
        layout.addWidget(log_group)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

    def _crear_layout_formato(self, titulo: str, combo: QComboBox) -> QVBoxLayout:
        """Función auxiliar para crear layouts de combo box."""
        layout = QVBoxLayout()
        layout.addWidget(QLabel(titulo))
        combo.addItem("Mejor calidad", "mejor")
        layout.addWidget(combo)
        return layout

    def _aplicar_estilos(self):
        """Configuración de estilos CSS para mostrar cómo cambiar colores."""
        self.info_label.setStyleSheet("""
            QLabel { 
                padding: 5px; 
                background-color: #f0f0f0; 
                border-radius: 4px; 
                border: 1px solid #cccccc;
            }
        """)
        self.boton_descargar.setStyleSheet("""
            QPushButton { 
                background-color: #4CAF50; 
                color: white; 
                font-weight: bold; 
                padding: 8px; 
                border-radius: 5px; 
            }
            QPushButton:hover { background-color: #45a049; }
            QPushButton:disabled { background-color: #cccccc; }
        """)
        self.boton_cancelar.setStyleSheet("""
            QPushButton { 
                background-color: #f44336; 
                color: white; 
                font-weight: bold; 
                padding: 8px; 
                border-radius: 5px; 
            }
            QPushButton:hover { background-color: #da190b; }
            QPushButton:disabled { background-color: #cccccc; }
        """)
        self.progreso_bar.setStyleSheet("""
            QProgressBar {
                border: 1px solid #bbbbbb;
                border-radius: 5px;
                text-align: center;
                background-color: #e0e0e0;
            }
            QProgressBar::chunk {
                background-color: #2196F3;
                border-radius: 5px;
            }
        """)


    def _conectar_senales(self):
        """Conecta eventos de widgets con métodos."""
        self.url_input.returnPressed.connect(self._obtener_info)
        self.boton_info.clicked.connect(self._obtener_info)
        self.boton_examinar.clicked.connect(self._examinar_directorio)
        self.solo_audio_check.toggled.connect(self._alternar_solo_audio)
        self.boton_descargar.clicked.connect(self._iniciar_descarga)
        self.boton_cancelar.clicked.connect(self._cancelar_descarga)
        self.boton_limpiar_log.clicked.connect(self._limpiar_log)

    def _alternar_solo_audio(self, checked: bool):
        """Habilita/deshabilita opciones según si es solo audio o video."""
        self.formato_combo.setEnabled(not checked)
        self.calidad_spin.setEnabled(checked)

    def _examinar_directorio(self):
        """Abre un diálogo para seleccionar el directorio de salida."""
        directorio = QFileDialog.getExistingDirectory(
            self, "Seleccionar Directorio de Salida", self.salida_input.text()
        )
        if directorio:
            self.salida_input.setText(directorio)

    @pyqtSlot()
    def _obtener_info(self):
        """Inicia el proceso en un hilo para obtener la información del video."""
        url = self.url_input.text().strip()
        if not url or not GestorSeguridad.validar_url(url):
            QMessageBox.critical(self, "Error", "URL inválida.")
            return

        self._actualizar_estado_ui(EstadoDescarga.OBTENIENDO_INFO)
        self._limpiar_combos()
        self.info_video = None
        self.info_label.setText("Obteniendo información. Por favor, espere...")
        self._registrar_mensaje("Iniciando obtención de metadatos del video...")
        
        self.worker = InfoWorker(url, self.descargador)
        self.worker.resultado.connect(self._actualizar_info_video)
        self.worker.error.connect(self._manejar_error_info)
        self.worker.finished.connect(lambda: self._actualizar_estado_ui(EstadoDescarga.INACTIVO))
        self.worker.start()

    def _limpiar_combos(self):
        """Restablece los ComboBox de formatos a sus valores por defecto."""
        self.formato_combo.clear()
        self.formato_combo.addItem("Mejor calidad", "mejor")
        self.audio_combo.clear()
        self.audio_combo.addItem("Mejor audio (para fusión o solo audio)", "mejor")

    @pyqtSlot(dict)
    def _actualizar_info_video(self, info: Dict[str, Any]):
        """Actualiza la UI con la información del video y los formatos disponibles."""
        self.info_video = info
        
        # Formatear duración (H:MM:SS)
        duracion = info.get('duracion', 0)
        h = duracion // 3600
        m = (duracion % 3600) // 60
        s = duracion % 60
        cadena_duracion = f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"
        
        info_texto = f"""
        <b>Título:</b> {info.get('titulo', 'Desconocido')}<br>
        <b>Duración:</b> {cadena_duracion}<br>
        """
        self.info_label.setText(info_texto)

        # Llenar ComboBoxes
        for formato in info.get('formatos_video', []):
            self.formato_combo.addItem(str(formato), formato.id_formato)
        for pista in info.get('pistas_audio', []):
            self.audio_combo.addItem(str(pista), pista.id_formato)
            
        # Asegura que la UI esté lista para descargar
        self._actualizar_estado_ui(EstadoDescarga.INACTIVO) 
        self._registrar_mensaje("Información de video cargada. ¡Listo para descargar!")

    @pyqtSlot(str)
    def _manejar_error_info(self, error_msg: str):
        """Muestra errores al obtener información del video."""
        self.info_video = None
        self.info_label.setText("No hay video cargado")
        self._limpiar_combos()
        self._registrar_mensaje(f"Error al obtener info: {error_msg}")
        self._actualizar_estado_ui(EstadoDescarga.INACTIVO)
        QMessageBox.critical(self, "Error al Obtener Info", error_msg)

    @pyqtSlot()
    def _iniciar_descarga(self):
        """Prepara y ejecuta la descarga."""
        if not self.info_video:
            QMessageBox.warning(self, "Advertencia", "Obtén la información del video primero.")
            return

        try:
            configuracion = ConfiguracionDescarga(
                url=self.url_input.text().strip(),
                ruta_salida=self.salida_input.text(),
                seleccion_formato=self.formato_combo.currentData() or "mejor",
                solo_audio=self.solo_audio_check.isChecked(),
                seleccion_audio=self.audio_combo.currentData() or "mejor",
                calidad_audio=self.calidad_spin.value()
            )

            self.worker = DescargaWorker(configuracion, self.descargador)
            self.worker.progreso_actualizado.connect(self._actualizar_progreso)
            self.worker.finalizado.connect(self._descarga_finalizada)
            self.worker.error.connect(self._manejar_error_descarga)
            
            self._actualizar_estado_ui(EstadoDescarga.DESCARGANDO)
            self.progreso_bar.setVisible(True)
            self._is_processing = False # Reinicia la bandera de procesamiento
            self._registrar_mensaje(f"Iniciando descarga de {self.info_video.get('titulo')}...")
            self.worker.start()

        except ValueError as e:
            QMessageBox.critical(self, "Error de Configuración", str(e))

    @pyqtSlot(dict)
    def _actualizar_progreso(self, datos: Dict[str, Any]):
        """Procesa el diccionario de progreso de yt-dlp y actualiza la UI de forma fiable."""
        estado = datos.get('status', '')
        
        if estado == 'downloading':
            self._is_processing = False 
            porcentaje: float = 0.0
            
            if '_percent_str' in datos and isinstance(datos['_percent_str'], str):
                try:
                    porcentaje = float(datos['_percent_str'].replace('%', '').strip())
                except (ValueError, AttributeError):
                    pass
            
            porcentaje_int = max(0, min(100, int(round(porcentaje))))
            self.progreso_bar.setValue(porcentaje_int)
            
            velocidad = datos.get('_speed_str', 'N/A')
            eta = datos.get('_eta_str', 'N/A')
            
            texto_progreso = f"Descargando... {porcentaje_int}%"
            if velocidad != 'N/A':
                texto_progreso += f" | Vel: {velocidad.strip()}"
            if eta != 'N/A':
                texto_progreso += f" | TR: {eta.strip()}"
            
            self.progreso_label.setText(texto_progreso)
            
        elif estado == 'finished':
            # Inicia el post-procesamiento (fusión/conversión).
            if not self._is_processing:
                self._is_processing = True
                self.progreso_bar.setValue(100)
                self.progreso_label.setText("Procesando/Fusionando archivo... (Esto puede tomar tiempo)")
                self._registrar_mensaje("Descarga de datos binarios completada. Iniciando post-procesamiento (fusión/conversión)...")

    @pyqtSlot(bool, str)
    def _descarga_finalizada(self, exito: bool, mensaje: str):
        """Maneja el resultado final y notifica al usuario."""
        self.progreso_bar.setVisible(False)
        self.progreso_bar.setValue(0)
        self.progreso_label.setText("")
        self._is_processing = False

        if exito:
            self._actualizar_estado_ui(EstadoDescarga.COMPLETADO)
            self._registrar_mensaje(f"COMPLETADO: {mensaje}. Archivo guardado en: {self.salida_input.text()}")
            QMessageBox.information(self, "Éxito", "La descarga se completó exitosamente.")
        else:
            self._actualizar_estado_ui(EstadoDescarga.CANCELADO)
            self._registrar_mensaje(f"CANCELADO: {mensaje}")
            QMessageBox.warning(self, "Cancelación", "Descarga cancelada por el usuario.")

    @pyqtSlot(str)
    def _manejar_error_descarga(self, error_msg: str):
        """Muestra errores críticos durante la descarga."""
        self._actualizar_estado_ui(EstadoDescarga.FALLIDO)
        self.progreso_bar.setVisible(False)
        self.progreso_bar.setValue(0)
        self.progreso_label.setText("")
        self._is_processing = False
        self._registrar_mensaje(f"ERROR CRÍTICO: {error_msg}")
        QMessageBox.critical(self, "Error de Descarga", f"La descarga falló:\n{error_msg}")

    def _cancelar_descarga(self):
        """Solicita la cancelación al worker."""
        if self.worker and isinstance(self.worker, DescargaWorker) and self.worker.isRunning():
            reply = QMessageBox.question(
                self, "Confirmar", "¿Deseas cancelar la descarga?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.worker.cancelar() 
                self._registrar_mensaje("Solicitud de cancelación enviada. Esperando la confirmación del worker...")

    def _actualizar_estado_ui(self, estado: EstadoDescarga):
        """Controla el estado de los botones y la barra de estado."""
        self.estado_actual = estado
        
        is_active = estado in [EstadoDescarga.OBTENIENDO_INFO, EstadoDescarga.DESCARGANDO]
        is_downloadable = estado == EstadoDescarga.INACTIVO and self.info_video is not None

        self.url_input.setEnabled(not is_active)
        self.boton_info.setEnabled(not is_active)
        self.boton_descargar.setEnabled(is_downloadable)
        self.boton_cancelar.setEnabled(estado == EstadoDescarga.DESCARGANDO)
        
        self.status_bar.showMessage(f"Estado: {estado.name.replace('_', ' ').title()}")
        self.info_group.setEnabled(self.info_video is not None or is_active)

    def _registrar_mensaje(self, mensaje: str):
        """Añade un mensaje al log y hace scroll al final."""
        timestamp = time.strftime("%H:%M:%S")
        self.log_text.append(f"[{timestamp}] {mensaje}")
        
        scrollbar: Optional[QScrollBar] = self.log_text.verticalScrollBar()
        if scrollbar:
            scrollbar.setValue(scrollbar.maximum())

    def _limpiar_log(self):
        """Limpia el log de actividad."""
        self.log_text.clear()
        self._registrar_mensaje("Log de actividad limpiado.")

    def closeEvent(self, event: QCloseEvent):
        """Maneja el cierre de la ventana, solicitando cancelación si hay una operación activa."""
        if self.worker and self.worker.isRunning():
            reply = QMessageBox.question(
                self, "Operación Activa", "¿Deseas forzar el cierre y detener la descarga?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.worker.cancelar()
                self.worker.wait(100) 
                event.accept()
            else:
                event.ignore()
        else:
            super().closeEvent(event)


# --- Función Principal ---

def main():
    """Punto de entrada de la aplicación."""
    app = QApplication(sys.argv)
    app.setApplicationName("Descargador de Videos Pro")
    
    # Advertencia sobre la dependencia crítica FFmpeg
    if not FFMPEG_BINARIO:
        QMessageBox.warning(
            None, "Advertencia FFmpeg", 
            "FFmpeg no se encontró.\n\n"
            "La **fusión de video/audio** (necesaria para la mejor calidad) y la **conversión a MP3** no funcionarán.\n"
            "Instala FFmpeg (p. ej., 'pip install imageio-ffmpeg')."
        )
    
    try:
        ventana = MainWindow()
        ventana.show()
        sys.exit(app.exec())
    except Exception as e:
        QMessageBox.critical(None, "Error Crítico", f"Fallo al iniciar: {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    main()