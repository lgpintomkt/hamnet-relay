"""Static text for offline synthesis. Never synthesize caller input or API messages."""
LINES = {
    "welcome": ("Welcome to the Ham Net Relay voice gateway.", "Bem-vindo ao serviço de voz do Ham Net Relay."),
    "released": ("Listening.", "Em escuta."),
    "identify": ("Enter your HAMNET ID followed by hash.", "Marque o seu identificador HAMNET seguido de cardinal."),
    "code": ("Enter your six digit authenticator code.", "Marque os seis dígitos do autenticador."),
    "retry": ("Please try again.", "Tente novamente."),
    "consent": ("Only licensed radio amateurs may connect. Press one to exclude your call sign and account from diagnostics, or two to include them.",
                "Se tem licença, prima um para excluir os seus dados do diagnóstico ou dois para incluir o indicativo e a conta. Caso contrário, desligue."),
    "network": ("Choose a network.", "Escolha a rede."),
    "talkgroup": ("Enter the talk group number followed by hash.", "Marque o número do grupo seguido de cardinal."),
    "blocked": ("Transmit unavailable. Listening.", "Transmissão indisponível. Em escuta."),
    "network_help": ("One D M R. Two Echo Link. Three All Star Link. Four Y S F. Five D Star. Six M seventeen. Seven P twenty five. Eight N X D N. Nine I A X Direct. Zero Beacon. Star I R L P if available.",
                "Um D M R. Dois Echo Link. Três All Star Link. Quatro Y S F. Cinco D Star. Seis M dezassete. Sete P vinte e cinco. Oito N X D N. Nove I A X Direct. Zero Beacon. Asterisco I R L P se disponível."),
    "provider": ("Choose a D M R provider. Hash for options.", "Escolha o servidor D M R. Cardinal para ouvir as opções."),
    "more": ("More providers. Hash for options.", "Mais servidores. Cardinal para ouvir as opções."),
    "provider_help": ("One Brand Meister. Two T G I F. Three Ham Things. Four System X. Five Am Comm. Six V K D M R. Seven D M R Plus. Eight A D N Systems. Nine B C Turbo Next Gen. Zero for more. Star to go back.",
                      "Um BrandMeister. Dois T G I F. Três HamThings. Quatro System X. Cinco AmComm. Seis V K D M R. Sete D M R Plus. Oito A D N Systems. Nove B C Turbo Next Gen. Zero para mais. Asterisco para voltar."),
    "more_help": ("One D V S P H Network. Two custom server. Three Free D M R. Star to go back.",
                  "Um D V S P H Network. Dois servidor personalizado. Três Free D M R. Asterisco para voltar."),
    "destination": ("Enter the destination number or shortcut followed by hash.", "Marque o número ou atalho do destino seguido de cardinal."),
    "invalid_group": ("Invalid destination. Try again.", "Destino inválido. Tente novamente."),
    "unsupported": ("Route unavailable.", "Opção indisponível."),
    "connecting": ("Connecting. Please wait.", "A ligar. Aguarde."),
    "receiving": ("Listening. Dial star nine, wait for the prompt, then nine to talk. Hash to release.",
                  "Em escuta. Marque asterisco nove, aguarde a indicação e prima nove para falar. Cardinal para parar."),
    "ready_ptt": ("Press nine now.", "Prima nove agora."),
    "transmitting": ("Transmit.", "Pode falar."),
    "help": ("Star nine, wait for the prompt, nine to talk. Hash to release. Star three to disconnect.",
             "Asterisco nove, aguarde a indicação, nove para falar. Cardinal para parar. Asterisco três para desligar."),
    "disconnecting": ("Disconnecting.", "A desligar."),
    "closed": ("Goodbye.", "Até breve."),
    "NETWORK_SETUP_REQUIRED": ("Finish network setup in the web app.", "Conclua a configuração da rede na aplicação web."),
    "DESTINATION_UNAVAILABLE": ("Destination unavailable. Check your saved entries.", "Destino indisponível. Verifique os destinos guardados."),
    "STATION_BUSY": ("Station busy.", "Estação ocupada."),
    "STATION_NOT_READY": ("Station preparing. Please call back.", "Estação em preparação. Ligue mais tarde."),
    "unavailable": ("Station or network unavailable.", "Estação ou rede indisponível."),
}


def phrase(event, lang):
    index = int(lang == "pt")
    text = LINES.get(event, LINES["unavailable"])[index]
    return text + " " + LINES["network_help"][index] if event == "network" else text
