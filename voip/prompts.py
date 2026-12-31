"""Static text for offline synthesis. Never synthesize caller input or API messages."""
LINES = {
    "identify": ("Enter your HAMNET ID followed by hash.", "Marque o seu identificador HAMNET seguido de cardinal."),
    "code": ("Enter your six digit authenticator code.", "Marque os seis dígitos do autenticador."),
    "retry": ("Please try again.", "Tente novamente."),
    "consent": ("If licensed, press one to connect with private diagnostics, or two to include your call sign and account. Otherwise hang up.",
                "Se tem licença, prima um para excluir os seus dados do diagnóstico ou dois para incluir o indicativo e a conta. Caso contrário, desligue."),
    "network": ("Press one for D M R.", "Prima um para D M R."),
    "provider": ("Press one for BrandMeister or star to go back.", "Prima um para BrandMeister ou asterisco para voltar."),
    "destination": ("Enter the talkgroup followed by hash.", "Marque o grupo de conversação seguido de cardinal."),
    "invalid_group": ("Invalid group. Try again.", "Grupo inválido. Tente novamente."),
    "unsupported": ("Route unavailable.", "Opção indisponível."),
    "connecting": ("Connecting. Please wait.", "A ligar. Aguarde."),
    "receiving": ("Listening. Dial star nine, wait for the tone, then nine to talk. Hash to release.",
                  "Em escuta. Marque asterisco nove, aguarde o sinal e prima nove para falar. Cardinal para parar."),
    "ready_ptt": ("Press nine now.", "Prima nove agora."),
    "transmitting": ("Transmit.", "Pode falar."),
    "help": ("Star nine, wait for the tone, nine to talk. Hash to release. Star three to disconnect.",
             "Asterisco nove, aguarde o sinal, nove para falar. Cardinal para parar. Asterisco três para desligar."),
    "disconnecting": ("Disconnecting.", "A desligar."),
    "closed": ("Goodbye.", "Até breve."),
    "NETWORK_SETUP_REQUIRED": ("Finish network setup in the web app.", "Conclua a configuração da rede na aplicação web."),
    "DESTINATION_UNAVAILABLE": ("Group unavailable. Check your saved groups.", "Grupo indisponível. Verifique os grupos guardados."),
    "STATION_BUSY": ("Station busy.", "Estação ocupada."),
    "STATION_NOT_READY": ("Station preparing. Please call back.", "Estação em preparação. Ligue mais tarde."),
    "unavailable": ("Station or network unavailable.", "Estação ou rede indisponível."),
}


def phrase(event, lang):
    return LINES.get(event, LINES["unavailable"])[int(lang == "pt")]
