"""Cliente mínimo de Gmail para el agente de soporte.

Contiene la clase ``Gmail`` (operaciones que llaman a la API) y funciones
auxiliares puras que solo leen los diccionarios que devuelve la API, sin
hacer peticiones de red.
"""

import base64
from email.message import EmailMessage

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.config import settings

# gmail.modify permite leer, etiquetar y enviar, pero no borrar definitivamente.
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
# Etiqueta que marca un mensaje como ya procesado por la IA (evita responder dos veces).
PROCESSED_LABEL = "ai-processed"
# Etiqueta que marca un hilo como escalado a una persona; la IA deja de contestarlo.
ESCALATED_LABEL = "needs-human"


class Gmail:
    def __init__(self) -> None:
        """Conecta con la API de Gmail de la cuenta configurada.

        - Usa solo el refresh token (``token=None``): la librería pide un
          access token nuevo automáticamente en la primera llamada.
        - Hace dos llamadas de red al construirse (perfil y etiquetas), así
          que falla aquí mismo si las credenciales de ``settings`` son malas.
        - ``self.address`` es la dirección de la cuenta; se usa para
          distinguir nuestros mensajes de los del cliente.
        - ``self.label_ids`` traduce nombre de etiqueta -> id de Gmail.
        """
        creds = Credentials(
            token=None,
            refresh_token=settings.google_refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            scopes=SCOPES,
        )
        self.service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.users = self.service.users()
        self.address = self.users.getProfile(userId="me").execute()["emailAddress"]
        self.label_ids = self._ensure_labels()

    def _ensure_labels(self) -> dict[str, str]:
        """Devuelve un mapa {nombre: id} de todas las etiquetas de la cuenta.

        Si ``ai-processed`` o ``needs-human`` no existen, las crea. El mapa se
        calcula una sola vez al iniciar: una etiqueta creada después en Gmail
        no aparecerá hasta volver a instanciar ``Gmail``.
        """
        labels = self.users.labels().list(userId="me").execute().get("labels", [])
        ids = {label["name"]: label["id"] for label in labels}
        for name in (PROCESSED_LABEL, ESCALATED_LABEL):
            if name not in ids:
                label = self.users.labels().create(userId="me", body={"name": name}).execute()
                ids[name] = label["id"]
        return ids

    def list_new_message_ids(self, max_results: int = 10) -> list[str]:
        """Ids de mensajes en la bandeja de entrada sin la etiqueta ``ai-processed``.

        - Devuelve ids de *mensajes*, no de hilos: un hilo con varias
          respuestas nuevas puede aparecer varias veces.
        - Solo lee la primera página (hasta ``max_results``); el resto se
          recoge en la siguiente ejecución.
        - Para que un mensaje no vuelva a salir hay que ponerle
          ``ai-processed`` con ``add_label``.
        """
        response = self.users.messages().list(
            userId="me",
            q=f"in:inbox -label:{PROCESSED_LABEL}",
            maxResults=max_results,
        ).execute()
        return [message["id"] for message in response.get("messages", [])]

    def get_message(self, message_id: str) -> dict:
        """Descarga un mensaje completo (cabeceras, cuerpo MIME, labelIds, threadId).

        El dict devuelto es el que esperan ``get_headers``, ``get_body``,
        ``has_attachments`` y ``send_reply``.
        """
        return self.users.messages().get(userId="me", id=message_id, format="full").execute()

    def get_thread(self, thread_id: str) -> dict:
        """Descarga un hilo completo; ``thread["messages"]`` va del más antiguo al más nuevo.

        Se usa para dar contexto a la IA (``format_thread``) y para saber si
        el hilo está escalado (``is_escalated``).
        """
        return self.users.threads().get(userId="me", id=thread_id, format="full").execute()

    def add_label(self, message_id: str, name: str) -> None:
        """Añade la etiqueta ``name`` (por nombre, no por id) a un mensaje.

        Lanza ``KeyError`` si el nombre no estaba en ``self.label_ids`` al
        iniciar; usa las constantes ``PROCESSED_LABEL`` / ``ESCALATED_LABEL``.
        Etiqueta solo ese mensaje, no el hilo entero.
        """
        self.users.messages().modify(
            userId="me", id=message_id, body={"addLabelIds": [self.label_ids[name]]}
        ).execute()

    def is_escalated(self, thread: dict) -> bool:
        """True si *algún* mensaje del hilo tiene la etiqueta ``needs-human``.

        Basta con escalar un mensaje para que todo el hilo quede en manos de
        una persona y la IA no vuelva a responder en él. Recibe el dict de
        ``get_thread``, no un id.
        """
        label_id = self.label_ids[ESCALATED_LABEL]
        return any(label_id in m.get("labelIds", []) for m in thread["messages"])

    def send_reply(self, message: dict, body: str) -> dict:
        """Envía ``body`` como respuesta en texto plano a ``message``, dentro del mismo hilo.

        - Destinatario: ``Reply-To`` si existe, si no ``From``.
        - Añade ``Re:`` al asunto solo si no lo tiene ya.
        - ``In-Reply-To``, ``References`` y ``threadId`` hacen que Gmail y el
          cliente del usuario lo muestren en la misma conversación.
        - Lanza ``KeyError`` si el mensaje original no tiene ``Message-ID``
          o ``From``.
        - El correo se envía de verdad: no hay modo borrador ni confirmación.

        Devuelve la respuesta de la API (incluye el id del mensaje enviado).
        """
        headers = get_headers(message)
        subject = headers.get("subject", "")
        reply = EmailMessage()
        reply["To"] = headers.get("reply-to") or headers["from"]
        reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        reply["In-Reply-To"] = headers["message-id"]
        reply["References"] = f"{headers.get('references', '')} {headers['message-id']}".strip()
        reply.set_content(body)
        raw = base64.urlsafe_b64encode(reply.as_bytes()).decode()
        return self.users.messages().send(
            userId="me", body={"raw": raw, "threadId": message["threadId"]}
        ).execute()


def get_headers(message: dict) -> dict[str, str]:
    """Cabeceras del mensaje como dict con nombres en minúscula (``"from"``, ``"subject"``...).

    Si una cabecera aparece varias veces (p. ej. ``Received``), se queda con
    la última.
    """
    return {h["name"].lower(): h["value"] for h in message["payload"].get("headers", [])}


def get_body(message: dict) -> str:
    """Texto del mensaje: la primera parte ``text/plain`` que encuentre, decodificada.

    Recorre el árbol MIME en profundidad. Si el correo solo trae HTML (sin
    parte de texto plano), devuelve el ``snippet`` de Gmail, que es un
    resumen corto, no el cuerpo completo. Incluye el texto citado de
    mensajes anteriores; usa ``strip_quoted`` para quitarlo.
    """

    def find_text(part: dict) -> str:
        data = part.get("body", {}).get("data")
        if part.get("mimeType") == "text/plain" and data:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        for child in part.get("parts", []):
            if text := find_text(child):
                return text
        return ""

    return find_text(message["payload"]) or message.get("snippet", "")


def has_attachments(message: dict) -> bool:
    """True si alguna parte MIME tiene nombre de archivo.

    Cuenta también imágenes incrustadas (logos de firmas, etc.), así que
    puede dar True en correos sin un adjunto "real".
    """

    def walk(part: dict) -> bool:
        return bool(part.get("filename")) or any(walk(p) for p in part.get("parts", []))

    return walk(message["payload"])


def strip_quoted(text: str) -> str:
    """Quita el texto citado que los clientes de correo añaden debajo de una respuesta.

    - Corta en la primera línea tipo ``On <fecha>, <persona> wrote:``.
    - Descarta cualquier línea que empiece por ``>``.
    - Solo reconoce el formato en inglés: un ``El ... escribió:`` de un
      cliente en español no se detecta y el historial citado se mantiene.
    """
    lines = []
    for line in text.splitlines():
        if line.startswith("On ") and line.rstrip().endswith("wrote:"):
            break
        if not line.startswith(">"):
            lines.append(line)
    return "\n".join(lines).strip()


def format_thread(thread: dict, own_address: str) -> str:
    """Convierte un hilo de Gmail en texto plano, del mensaje más antiguo al más nuevo.

    Es el texto que se pasa a la IA como contexto. Cada mensaje se etiqueta
    como ``Harbor & Pine support`` si el remitente contiene ``own_address``
    (normalmente ``Gmail.address``) o como ``Customer`` en otro caso. El
    asunto se toma del primer mensaje y a cada cuerpo se le aplica
    ``strip_quoted``.
    """
    first = get_headers(thread["messages"][0])
    parts = [f"Subject: {first.get('subject', '')}"]
    for message in thread["messages"]:
        sender = get_headers(message).get("from", "")
        role = "Harbor & Pine support" if own_address.lower() in sender.lower() else "Customer"
        parts.append(f"{role} ({sender}):\n{strip_quoted(get_body(message))}")
    return "\n\n".join(parts)
