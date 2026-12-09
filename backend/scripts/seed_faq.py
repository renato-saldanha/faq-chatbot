import asyncio

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import async_session_maker
from app.models import Categoria, FaqItem, FaqParafrase

SEED = [
    (
        "conta",
        "Conta",
        [
            ("Como eu cadastro uma conta nova?", "Acesse a página de cadastro e preencha seu e-mail e senha."),
            (
                "Como recupero minha senha?",
                "Clique em 'Esqueci minha senha' na tela de login e siga as instruções enviadas por e-mail.",
            ),
            ("Como cancelo minha conta?", "Entre em contato pelo suporte para solicitar o encerramento do cadastro."),
            ("Posso mudar meu e-mail de cadastro?", "Sim, isso pode ser feito nas configurações da conta."),
            (
                "Não lembro qual e-mail usei para me cadastrar, como descubro?",
                "Entre em contato pelo suporte informando seu nome completo e telefone para localizarmos o cadastro.",
            ),
            (
                "Como altero minha senha atual?",
                "Acesse configurações da conta, opção 'Segurança', e defina uma nova senha.",
            ),
            (
                "Posso ter mais de uma conta com o mesmo e-mail?",
                "Não, cada e-mail pode estar vinculado a apenas uma conta.",
            ),
            (
                "Como excluo meus dados pessoais?",
                "Solicite a exclusão pelo suporte — o processo segue a LGPD e leva até 15 dias úteis.",
            ),
            (
                "Meu login foi bloqueado, o que houve?",
                "Bloqueios ocorrem após várias tentativas de senha incorreta — aguarde 15 minutos ou redefina a senha.",
            ),
            (
                "Como ativo a verificação em duas etapas?",
                "Acesse configurações de segurança e ative a opção 'Verificação em duas etapas', vinculando um app.",
            ),
        ],
    ),
    (
        "pagamentos",
        "Pagamentos",
        [
            ("Quais formas de pagamento são aceitas?", "Aceitamos cartão de crédito, boleto e Pix."),
            ("Como solicito reembolso?", "Solicite o reembolso pelo suporte em até 7 dias após a compra."),
            ("A fatura não chegou, o que faço?", "Verifique sua caixa de spam ou entre em contato com o suporte."),
            ("Posso parcelar minha compra?", "Sim, em até 12x no cartão de crédito."),
            ("Como altero o cartão cadastrado?", "Acesse configurações de pagamento e edite o cartão salvo."),
            (
                "O pagamento por Pix demora quanto tempo para confirmar?",
                "A confirmação do Pix costuma ocorrer em poucos minutos após o pagamento.",
            ),
            (
                "Posso emitir nota fiscal da compra?",
                "Sim, a nota fiscal é enviada automaticamente por e-mail após a confirmação do pagamento.",
            ),
            (
                "O que fazer se meu cartão foi recusado?",
                "Confirme os dados do cartão e o limite disponível, ou tente outra forma de pagamento.",
            ),
            (
                "Como cancelo uma assinatura recorrente?",
                "Acesse 'Minhas assinaturas' nas configurações e selecione 'Cancelar renovação automática'.",
            ),
            (
                "É possível pagar com mais de um cartão?",
                "No momento cada pedido aceita apenas um método de pagamento por vez.",
            ),
        ],
    ),
    (
        "suporte",
        "Suporte Técnico",
        [
            (
                "O aplicativo não abre, o que faço?",
                "Tente reinstalar o aplicativo ou verificar atualizações disponíveis.",
            ),
            ("Como reporto um bug?", "Envie os detalhes do problema pelo formulário de contato do suporte."),
            ("O site está fora do ar?", "Verifique nossa página de status para atualizações sobre disponibilidade."),
            ("Como falo com um atendente humano?", "Use o botão de contato no rodapé do site para abrir um chamado."),
            ("Qual o horário de atendimento?", "Nosso suporte funciona de segunda a sexta, das 9h às 18h."),
            (
                "O aplicativo está muito lento, o que fazer?",
                "Feche outros aplicativos em segundo plano e verifique sua conexão com a internet.",
            ),
            (
                "Como limpo o cache do aplicativo?",
                "Acesse as configurações do seu dispositivo, encontre o aplicativo e selecione 'Limpar cache'.",
            ),
            (
                "Perdi o acesso ao meu e-mail cadastrado, como faço?",
                "Entre em contato com o suporte apresentando um documento para verificação de identidade.",
            ),
            (
                "Existe suporte por telefone?",
                "No momento o atendimento é feito por chat e e-mail — não oferecemos suporte telefônico.",
            ),
            (
                "Como acompanho o status do meu chamado?",
                "Acesse 'Meus chamados' na área de suporte para ver o andamento e histórico de respostas.",
            ),
        ],
    ),
    (
        "entrega",
        "Entrega",
        [
            ("Qual o prazo de entrega?", "O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região."),
            ("Como rastreio meu pedido?", "Acesse 'Meus pedidos' e clique em 'Rastrear' para ver a localização atual."),
            (
                "Posso alterar o endereço de entrega após a compra?",
                "Sim, desde que o pedido ainda não tenha sido despachado.",
            ),
            (
                "O que faço se o pedido não chegou no prazo?",
                "Entre em contato com o suporte informando o número do pedido para investigação.",
            ),
            (
                "Vocês entregam em todo o Brasil?",
                "Sim, entregamos para todos os estados, com prazos variando por região.",
            ),
            (
                "Como funciona a entrega expressa?",
                "A entrega expressa reduz o prazo para até 2 dias úteis em regiões atendidas, com custo adicional.",
            ),
            (
                "Recebi um produto errado, o que faço?",
                "Entre em contato pelo suporte em até 7 dias para solicitar troca sem custo.",
            ),
            (
                "É possível retirar o pedido em loja física?",
                "Sim, selecione a opção 'Retirar na loja' durante o checkout, quando disponível na sua região.",
            ),
        ],
    ),
    (
        "conta-premium",
        "Conta Premium",
        [
            (
                "O que está incluso no plano Premium?",
                "O plano Premium inclui suporte prioritário, frete grátis e acesso antecipado a promoções.",
            ),
            (
                "Como faço upgrade para o plano Premium?",
                "Acesse 'Minha assinatura' nas configurações e selecione 'Fazer upgrade'.",
            ),
            (
                "Posso cancelar o Premium a qualquer momento?",
                "Sim, o cancelamento pode ser feito a qualquer momento, sem multa.",
            ),
            (
                "O plano Premium tem período de teste gratuito?",
                "Sim, oferecemos 7 dias de teste gratuito para novos assinantes.",
            ),
            (
                "Quais os valores do plano Premium?",
                "Consulte os valores atualizados na página 'Planos', dentro das configurações da conta.",
            ),
            (
                "Perco os benefícios se atrasar o pagamento do Premium?",
                "Sim, os benefícios ficam suspensos até a regularização do pagamento.",
            ),
        ],
    ),
    (
        "seguranca",
        "Segurança e Privacidade",
        [
            (
                "Meus dados são compartilhados com terceiros?",
                "Não compartilhamos dados pessoais com terceiros sem seu consentimento, conforme a LGPD.",
            ),
            (
                "Como denuncio uma atividade suspeita na minha conta?",
                "Use 'Denunciar atividade suspeita' nas configurações de segurança ou contate o suporte.",
            ),
            (
                "Vocês armazenam os dados do meu cartão de crédito?",
                "Não — o processamento é feito por um parceiro de pagamento certificado, dados não passam por nós.",
            ),
            (
                "Como faço para baixar uma cópia dos meus dados?",
                "Solicite pela opção 'Exportar meus dados' nas configurações de privacidade da conta.",
            ),
            (
                "Recebi um e-mail suspeito em nome da empresa, o que faço?",
                "Não clique em links suspeitos e encaminhe o e-mail para nosso canal de segurança para análise.",
            ),
            (
                "Posso usar login social (Google/Apple) para acessar minha conta?",
                "Sim, você pode vincular sua conta a um login social nas configurações de segurança.",
            ),
        ],
    ),
]


# Cinco paráfrases por pergunta do seed (PRD §6 F01): as duas primeiras curtas (até 12 palavras), as três últimas
# longas (pelo menos 14), com as palavras de quem pergunta. A busca embedding dá a cada item o maior cosseno entre
# a pergunta e os vetores do item e das paráfrases dele.
PARAFRASES_DO_SEED: dict[str, tuple[str, ...]] = {
    "Como eu cadastro uma conta nova?": (
        "quero criar um perfil no site",
        "onde faço meu registro para começar a comprar?",
        (
            "Oi, nunca comprei aqui e queria me inscrever na loja, mas não acho onde fica a tela para criar minha "
            "conta com e-mail e senha."
        ),
        (
            "Vi uma promoção no Instagram e quero aproveitar, só que ainda não tenho login. Como faço pra me "
            "registrar na loja?"
        ),
        (
            "Sou cliente novo, abri o site agora pelo celular e queria abrir uma conta nova para finalizar o "
            "primeiro pedido. Qual o caminho?"
        ),
    ),
    "Como recupero minha senha?": (
        "esqueci minha senha",
        "como redefinir a senha pelo link do e-mail?",
        (
            "Fui entrar na minha conta hoje e simplesmente esqueci a senha, não faço ideia de qual era. Tem como "
            "receber um e-mail pra cadastrar outra?"
        ),
        (
            "Fiquei meses sem acessar a loja e agora não lembro a senha. Na tela de login tem alguma opção pra eu "
            "receber instruções por e-mail e voltar a entrar?"
        ),
        (
            "Troquei de celular e o navegador não salvou minha senha, não lembro qual era. Preciso de ajuda pra "
            "recuperar o acesso, já que não consigo entrar."
        ),
    ),
    "Como cancelo minha conta?": (
        "quero encerrar meu cadastro",
        "quero fechar minha conta, como faço?",
        (
            "Não pretendo mais comprar na loja e quero encerrar minha conta. Procurei nas configurações e não achei "
            "botão nenhum, como peço o cancelamento?"
        ),
        (
            "Me mudei de país e não vou mais usar a loja, então queria cancelar meu cadastro. Preciso falar com "
            "alguém do suporte para isso?"
        ),
        (
            "Comprei duas vezes aqui, mas não gostei do serviço e quero desativar minha conta por completo. Qual o "
            "procedimento para encerrar o cadastro?"
        ),
    ),
    "Posso mudar meu e-mail de cadastro?": (
        "dá pra trocar o e-mail da minha conta?",
        "quero atualizar meu endereço de e-mail cadastrado",
        (
            "Parei de usar meu e-mail antigo do trabalho e queria colocar o e-mail pessoal na minha conta da loja. "
            "Consigo trocar nas configurações?"
        ),
        (
            "Digitei meu e-mail errado quando me cadastrei, faltou uma letra, e agora quero corrigir. Tem como "
            "alterar o e-mail da conta?"
        ),
        (
            "Criei meu perfil com um e-mail que vou deixar de usar. Preciso colocar outro endereço no cadastro, é "
            "possível fazer isso por conta própria?"
        ),
    ),
    "Não lembro qual e-mail usei para me cadastrar, como descubro?": (
        "esqueci com qual e-mail me cadastrei",
        "como descobrir o e-mail da minha conta?",
        (
            "Tenho certeza que já tenho cadastro na loja, mas uso uns três e-mails diferentes e não sei qual deles "
            "usei. Como faço pra descobrir qual é o da minha conta?"
        ),
        (
            "Quero entrar na minha conta, só que nem o e-mail de login eu lembro, quanto mais a senha. Tem como "
            "vocês acharem meu cadastro pelo meu nome?"
        ),
        (
            "Fiz um pedido há um tempão e agora não sei com que e-mail me registrei, então não consigo nem entrar na"
            " conta. O que eu faço?"
        ),
    ),
    "Como altero minha senha atual?": (
        "quero trocar minha senha",
        "onde mudo a senha da conta nas configurações?",
        (
            "Lembro da minha senha atual, mas acho ela fraca e quero colocar uma mais segura. Em que parte das "
            "configurações eu troco?"
        ),
        (
            "Vi uma dica de segurança para trocar as senhas de tempos em tempos. Estou logado na minha conta, qual o"
            " caminho pra definir uma senha nova?"
        ),
        (
            "Faz tempo que uso a mesma senha em tudo e decidi atualizar a da loja. Já estou dentro da conta, onde "
            "fica a opção de alterar a senha?"
        ),
    ),
    "Posso ter mais de uma conta com o mesmo e-mail?": (
        "dá pra criar duas contas usando o mesmo e-mail?",
        "o mesmo e-mail serve para dois cadastros?",
        (
            "Eu e minha esposa compartilhamos um único e-mail e queríamos cada um ter seu perfil na loja. Dá pra "
            "abrir duas contas com esse mesmo endereço?"
        ),
        (
            "Já tenho uma conta pessoal e agora quero abrir outra para minha empresa, só que só tenho um e-mail. O "
            "sistema deixa cadastrar de novo com ele?"
        ),
        (
            "Tentei me cadastrar de novo para separar meus pedidos e apareceu que o e-mail já está em uso. Posso ter"
            " dois perfis com o mesmo e-mail?"
        ),
    ),
    "Como excluo meus dados pessoais?": (
        "quero que apaguem meus dados da loja",
        "pedido de exclusão de dados pela LGPD",
        (
            "Quero exercer meu direito de ser esquecido: peço que apaguem tudo que vocês têm sobre mim, nome, "
            "endereço, telefone. Como faço esse pedido?"
        ),
        (
            "Não quero mais que a loja guarde minhas informações pessoais no sistema. Como solicito que eliminem meu"
            " histórico e cadastro? Quanto tempo leva?"
        ),
        (
            "Recebi muita propaganda e decidi pedir a remoção dos meus dados pessoais dos seus servidores, com base "
            "na lei de proteção de dados. Qual o procedimento?"
        ),
    ),
    "Meu login foi bloqueado, o que houve?": (
        "minha conta bloqueou ao entrar",
        "por que não consigo logar, aparece que o acesso está bloqueado?",
        (
            "Errei a senha várias vezes seguidas e agora o site diz que o login está bloqueado. Quanto tempo preciso"
            " esperar para tentar de novo?"
        ),
        (
            "Estava tentando entrar na minha conta e depois de algumas tentativas apareceu uma mensagem de bloqueio "
            "temporário. Por que isso aconteceu?"
        ),
        (
            "Digitei a senha errada umas cinco vezes e agora nem deixa eu tentar. Meu acesso ficou travado, o que "
            "aconteceu e como libero?"
        ),
    ),
    "Como ativo a verificação em duas etapas?": (
        "quero ativar autenticação em dois fatores",
        "como colocar uma camada extra de segurança no login com aplicativo autenticador?",
        (
            "Quero deixar minha conta mais protegida, tipo pedir um código do celular toda vez que eu entrar. Onde "
            "ativo isso nas configurações?"
        ),
        (
            "Ouvi falar de 2FA e queria usar o Google Authenticator na minha conta da loja. Como configuro a "
            "verificação em duas etapas?"
        ),
        (
            "Depois de ver no jornal sobre invasões de contas, quero ligar o código de segurança em dois passos no "
            "meu perfil. Qual o caminho?"
        ),
    ),
    "Quais formas de pagamento são aceitas?": (
        "como posso pagar meu pedido?",
        "dá pra pagar com boleto, cartão ou outro meio?",
        (
            "Vou fazer minha primeira compra aí e queria saber quais meios de pagamento vocês aceitam, porque não "
            "tenho cartão de crédito. Dá pra pagar de outro jeito?"
        ),
        (
            "Estou montando o carrinho e antes de finalizar quero saber se vocês trabalham com Pix ou só com cartão "
            "e boleto."
        ),
        (
            "Meu cartão tem pouco limite e prefiro pagar à vista no boleto ou no Pix. Que opções de pagamento a loja"
            " oferece no checkout?"
        ),
    ),
    "Como solicito reembolso?": (
        "quero meu dinheiro de volta",
        "como peço a devolução do valor que paguei?",
        (
            "Comprei um fone na semana passada, mudei de ideia e quero o estorno do valor pago. Como faço o pedido "
            "de reembolso e qual o prazo?"
        ),
        "Fiz uma compra ontem, me arrependi e queria receber o dinheiro de volta no cartão. Pra quem peço isso?",
        (
            "Paguei um pedido duas vezes por engano e preciso que devolvam o valor cobrado a mais. Como solicito o "
            "reembolso?"
        ),
    ),
    "A fatura não chegou, o que faço?": (
        "não recebi a fatura por e-mail",
        "cadê meu boleto? não chegou nada",
        (
            "Fiz o pedido ontem e escolhi pagar no boleto, mas até agora não chegou a fatura no meu e-mail. Já olhei"
            " na caixa de entrada e nada. O que eu faço?"
        ),
        (
            "Todo mês recebia a fatura da loja e este mês ela simplesmente não apareceu. Vence daqui a dois dias e "
            "não quero atrasar, como consigo ela?"
        ),
        (
            "Esperei o e-mail com a cobrança do meu pedido e nada chegou. Será que foi pro spam? Como faço para "
            "receber a fatura?"
        ),
    ),
    "Posso parcelar minha compra?": (
        "dá pra dividir em vezes?",
        "tem parcelamento no cartão? em quantas vezes?",
        (
            "Estou querendo comprar um notebook de valor mais alto e não consigo pagar tudo de uma vez. Dá pra "
            "dividir em várias parcelas no cartão?"
        ),
        (
            "Qual o número máximo de parcelas que vocês oferecem? Quero pagar uma geladeira aos poucos, sem pesar no"
            " orçamento do mês."
        ),
        "No carrinho só aparece pagamento à vista. Existe a opção de parcelar no cartão de crédito?",
    ),
    "Como altero o cartão cadastrado?": (
        "trocar o cartão salvo na conta",
        "quero atualizar os dados do cartão que está salvo",
        (
            "Meu cartão venceu e veio um novo com outro número. Como faço pra substituir o cartão que ficou salvo na"
            " minha conta?"
        ),
        (
            "Cadastrei o cartão do meu marido e agora quero deixar o meu no lugar. Onde edito o cartão salvo nas "
            "configurações?"
        ),
        (
            "Quero que as próximas compras sejam cobradas em outro cartão que não o que está gravado no meu perfil. "
            "Como mudo?"
        ),
    ),
    "O pagamento por Pix demora quanto tempo para confirmar?": (
        "em quanto tempo o Pix é confirmado?",
        "paguei com Pix e ainda não confirmou",
        (
            "Acabei de pagar meu pedido via Pix e o status ainda aparece como aguardando pagamento. Quanto tempo "
            "leva pra confirmar?"
        ),
        (
            "Fiz o Pix pelo app do banco há uns minutos e o site não atualizou. É normal? Qual o tempo normal de "
            "confirmação?"
        ),
        (
            "Preciso garantir uma promoção que acaba hoje. Se eu pagar no Pix agora, em quanto tempo o pagamento é "
            "reconhecido pelo sistema?"
        ),
    ),
    "Posso emitir nota fiscal da compra?": (
        "como consigo a NF do meu pedido?",
        "vocês mandam nota fiscal?",
        (
            "Comprei uma impressora para a minha empresa e preciso da nota fiscal para a contabilidade. Como faço "
            "pra receber?"
        ),
        (
            "Meu pedido já foi pago e não recebi a nota fiscal no e-mail. Dá pra emitir a nota dessa compra e quando"
            " ela chega?"
        ),
        "Preciso de comprovante fiscal da compra com meu CPF para garantia. A loja emite nota fiscal?",
    ),
    "O que fazer se meu cartão foi recusado?": (
        "meu cartão não passou",
        "pagamento negado no cartão, e agora?",
        (
            "Tentei finalizar a compra e deu 'cartão recusado', mas tenho limite e os dados estão certos. O que eu "
            "posso fazer?"
        ),
        (
            "No checkout apareceu que a transação do meu cartão de crédito foi negada. Já tentei duas vezes. Como "
            "resolvo para concluir o pedido?"
        ),
        (
            "Meu cartão foi recusado na hora de pagar o pedido e a promoção está acabando. Tem alguma alternativa "
            "pra pagar?"
        ),
    ),
    "Como cancelo uma assinatura recorrente?": (
        "parar a cobrança automática mensal",
        "cancelar renovação automática",
        (
            "Fui cobrado de novo este mês por uma assinatura e não quero mais continuar pagando. Onde cancelo a "
            "renovação automática?"
        ),
        (
            "Assinei um serviço mensal, mas não vou usar mais e não quero ser cobrado no próximo ciclo. Como desligo"
            " a cobrança recorrente?"
        ),
        (
            "Quero interromper a assinatura que renova sozinha no meu cartão todo mês. Em que parte das "
            "configurações faço isso?"
        ),
    ),
    "É possível pagar com mais de um cartão?": (
        "dá pra dividir o pagamento em dois cartões?",
        "posso usar dois cartões no mesmo pedido?",
        "Meu limite não cobre o valor total da compra. Posso pagar uma parte em um cartão e o restante em outro?",
        (
            "Eu e meu irmão vamos dividir uma compra e cada um quer pagar metade no seu próprio cartão. O checkout "
            "permite isso?"
        ),
        (
            "Quero passar R$ 300 num cartão e o restante em outro no mesmo pedido. A loja aceita pagamento com dois "
            "cartões ao mesmo tempo?"
        ),
    ),
    "O aplicativo não abre, o que faço?": (
        "app não está abrindo",
        "o aplicativo fecha sozinho quando tento abrir",
        (
            "Baixei o app da loja ontem e hoje quando clico no ícone ele nem abre, fica tela preta e volta pra tela "
            "inicial. O que eu faço?"
        ),
        (
            "Depois da última atualização do celular, o aplicativo parou de abrir de vez. Já reiniciei o aparelho. "
            "Como resolvo?"
        ),
        "Preciso ver uma oferta, mas o aplicativo trava na abertura e não carrega nada. Tem alguma solução?",
    ),
    "Como reporto um bug?": (
        "encontrei um erro no sistema, onde aviso?",
        "como relatar um defeito do site ou app?",
        (
            "Percebi que o botão de finalizar compra não funciona quando escolho Pix, parece um erro de programação."
            " Como informo isso pra equipe técnica?"
        ),
        (
            "Achei uma falha estranha no app: a tela do carrinho mostra o valor errado. Quero avisar vocês, para "
            "onde mando os detalhes?"
        ),
        (
            "Sou desenvolvedora e notei um problema na página de perfil que só acontece no meu navegador. Como faço "
            "pra reportar esse bug?"
        ),
    ),
    "O site está fora do ar?": (
        "o site caiu?",
        "a loja online está instável ou com problema?",
        (
            "Tento abrir o site da loja há uma hora e só aparece erro de página indisponível. Vocês estão fora do ar"
            " ou o problema é na minha internet?"
        ),
        (
            "Ninguém aqui em casa consegue acessar o site agora, nem no celular nem no computador. Tem alguma "
            "manutenção ou queda acontecendo?"
        ),
        (
            "Hoje cedo o site carregava normalmente, mas agora dá erro 503. Onde vejo se é uma instabilidade geral "
            "de vocês?"
        ),
    ),
    "Como falo com um atendente humano?": (
        "quero falar com uma pessoa de verdade",
        "como abro um chamado com o suporte?",
        (
            "Esse chat não está resolvendo meu problema e preciso conversar com um atendente de verdade. Onde "
            "encontro o contato?"
        ),
        (
            "Já tentei me virar sozinho, mas meu caso é complicado. Existe um jeito de eu ser atendido por alguém da"
            " equipe e não por robô?"
        ),
        (
            "Estou cansada de respostas automáticas. Qual é o caminho para chamar uma pessoa do suporte para me "
            "ajudar com meu pedido?"
        ),
    ),
    "Qual o horário de atendimento?": (
        "que horas o suporte funciona?",
        "vocês atendem aos sábados e domingos?",
        (
            "Preciso falar com o suporte e queria saber em que dias e horários vocês atendem, pra não mandar "
            "mensagem fora do expediente."
        ),
        "Trabalho o dia todo e só consigo falar à noite. O atendimento de vocês vai até que horas?",
        "Mandei mensagem no domingo e ninguém respondeu. Qual o horário de funcionamento do atendimento?",
    ),
    "O aplicativo está muito lento, o que fazer?": (
        "app travando e demorando para carregar",
        "como melhorar a velocidade do aplicativo?",
        (
            "O aplicativo da loja abre, mas cada tela demora uma eternidade pra carregar e às vezes congela. O que "
            "posso fazer pra ele ficar mais rápido?"
        ),
        (
            "Ultimamente toda vez que navego pelos produtos no app ele fica engasgando e lento. Meu celular é novo, "
            "o que pode ser?"
        ),
        (
            "Na hora de finalizar a compra, o aplicativo fica extremamente lento e demora para responder aos toques."
            " Tem alguma dica pra resolver?"
        ),
    ),
    "Como limpo o cache do aplicativo?": (
        "apagar cache do app",
        "onde fica a opção limpar cache no celular?",
        (
            "Me disseram que limpar o cache resolve problemas no aplicativo, mas não sei fazer isso. Qual o passo a "
            "passo no meu aparelho?"
        ),
        (
            "Quero liberar espaço e apagar os arquivos temporários do app da loja pelas configurações do Android. "
            "Como limpo o cache?"
        ),
        (
            "O suporte me pediu para limpar os arquivos temporários do aplicativo, mas não encontro onde. Como faço "
            "isso no meu celular?"
        ),
    ),
    "Perdi o acesso ao meu e-mail cadastrado, como faço?": (
        "não tenho mais acesso ao e-mail da conta",
        "perdi a conta de e-mail que usei no cadastro",
        (
            "Minha conta de e-mail antiga foi desativada e era a que eu usava na loja. Agora não recebo os códigos "
            "nem consigo entrar. Como provo que sou o dono?"
        ),
        (
            "Esqueci a senha do meu e-mail e não consigo mais abrir a caixa de entrada que está cadastrada aqui. "
            "Como faço pra continuar acessando minha conta da loja?"
        ),
        (
            "O provedor do meu e-mail acabou e perdi tudo, inclusive o endereço cadastrado na loja. Dá pra confirmar"
            " minha identidade com documento para recuperar a conta?"
        ),
    ),
    "Existe suporte por telefone?": (
        "tem número de telefone para ligar?",
        "vocês atendem por ligação?",
        "Prefiro resolver as coisas conversando por voz. Tem um telefone da central pra eu ligar e falar com alguém?",
        (
            "Minha avó não sabe usar chat e queria ligar para a loja para resolver um problema do pedido dela. Qual "
            "o número da central de atendimento?"
        ),
        "Procurei no site e não achei nenhum telefone de contato. Vocês têm atendimento telefônico ou só por chat?",
    ),
    "Como acompanho o status do meu chamado?": (
        "ver andamento do meu protocolo",
        "onde vejo a resposta da minha solicitação ao suporte?",
        (
            "Abri uma solicitação no suporte há três dias e ninguém me deu retorno. Onde vejo o andamento e as "
            "respostas do meu chamado?"
        ),
        (
            "Mandei um problema para o suporte e recebi um número de protocolo, mas não sei onde consulto o "
            "histórico de respostas. Como acompanho?"
        ),
        (
            "Quero saber em que pé está o atendimento que eu abri semana passada sobre um problema técnico. Dá pra "
            "ver o status do chamado em algum lugar?"
        ),
    ),
    "Qual o prazo de entrega?": (
        "em quantos dias chega?",
        "quanto tempo demora pra receber a compra?",
        (
            "Estou pensando em comprar um tênis aí e moro no interior de Minas. Em quanto tempo ele costuma chegar "
            "na minha casa?"
        ),
        (
            "Preciso de um presente para o aniversário de um amigo daqui a duas semanas. Se eu pedir hoje, dá tempo "
            "de chegar? Qual o prazo normal de entrega?"
        ),
        (
            "Acabei de fechar o pedido e queria ter uma ideia de quantos dias úteis a loja leva para entregar na "
            "minha região."
        ),
    ),
    "Como rastreio meu pedido?": (
        "onde vejo por onde está meu pedido?",
        "código de rastreamento da compra",
        (
            "Comprei um monitor há quatro dias e queria saber em que lugar a encomenda está agora. Onde acompanho o "
            "rastreio?"
        ),
        (
            "Recebi a confirmação do pedido, mas não sei como acompanhar o trajeto do pacote até chegar em casa. Tem"
            " como rastrear pelo site?"
        ),
        (
            "Quero saber se meu pacote já saiu do centro de distribuição. Em que tela eu consulto a localização "
            "atual do pedido?"
        ),
    ),
    "Posso alterar o endereço de entrega após a compra?": (
        "trocar o endereço do pedido já feito",
        "errei o endereço na hora de comprar, dá pra corrigir?",
        (
            "Fiz uma compra ontem e coloquei o endereço da minha casa antiga sem querer. Ainda dá pra mudar o local "
            "de entrega do pedido?"
        ),
        (
            "Vou viajar e quero que a encomenda que já paguei seja enviada para a casa da minha mãe. É possível "
            "mudar o endereço depois de comprar?"
        ),
        (
            "Acabei de finalizar o pedido e percebi que errei o número da casa no endereço de entrega. Dá pra "
            "atualizar o endereço agora?"
        ),
    ),
    "O que faço se o pedido não chegou no prazo?": (
        "meu pedido está atrasado",
        "passou do prazo e a encomenda não chegou",
        "O prazo que vocês me deram pra entrega venceu ontem e até agora nada do meu pedido chegar. O que eu faço?",
        (
            "Comprei um presente de aniversário com entrega prevista para sexta, hoje já é terça e o pacote não "
            "apareceu. Como resolvo isso?"
        ),
        (
            "Estou esperando minha encomenda há mais de 15 dias, muito além do que o site informou. Como peço uma "
            "investigação do que aconteceu?"
        ),
    ),
    "Vocês entregam em todo o Brasil?": (
        "fazem entrega para o meu estado?",
        "entregam no Norte e Nordeste?",
        (
            "Moro no Acre, bem longe, e queria saber se a loja consegue enviar para minha cidade ou se só atende o "
            "Sul e Sudeste."
        ),
        (
            "Tenho uma tia em Manaus e queria mandar um presente de aniversário daqui. Vocês enviam para qualquer "
            "estado do país?"
        ),
        "Antes de colocar produtos no carrinho, quero saber se existe alguma região do Brasil que a loja não atende.",
    ),
    "Como funciona a entrega expressa?": (
        "tem entrega rápida? quanto custa?",
        "quero receber mais rápido, tem frete expresso?",
        (
            "Preciso muito que meu pedido chegue em poucos dias. Vocês têm uma modalidade mais rápida de envio? Em "
            "quanto tempo chega e se custa mais?"
        ),
        (
            "Vi uma opção de frete expresso no carrinho e fiquei na dúvida: quantos dias úteis ela reduz e qual a "
            "diferença no valor?"
        ),
        (
            "Vou viajar na semana que vem e quero a compra antes disso. Dá pra pagar um extra pra receber em até "
            "dois dias?"
        ),
    ),
    "Recebi um produto errado, o que faço?": (
        "veio outro produto na caixa",
        "chegou item diferente do que comprei, como troco?",
        "Pedi uma camiseta azul tamanho M e chegou uma preta tamanho G. Como faço para trocar sem pagar nada?",
        (
            "Abri a caixa e dentro tinha um carregador, não o fone de ouvido que comprei. Quero a troca do produto "
            "certo, como procedo?"
        ),
        (
            "O pedido chegou ontem, mas o item é completamente diferente do que está no meu pedido. Qual o prazo e o"
            " caminho pra pedir a troca?"
        ),
    ),
    "É possível retirar o pedido em loja física?": (
        "tem retirada na loja?",
        "posso buscar a compra pessoalmente em vez de receber em casa?",
        (
            "Não vou estar em casa nos próximos dias e preferia ir buscar o pedido numa loja de vocês. Dá pra "
            "escolher isso na hora da compra?"
        ),
        (
            "Moro perto de uma unidade física da loja e queria evitar pagar frete. Existe a opção de retirar lá o "
            "que eu comprar pelo site?"
        ),
        (
            "Quero comprar online e passar para pegar o produto numa loja da minha cidade. Como seleciono a retirada"
            " no checkout?"
        ),
    ),
    "O que está incluso no plano Premium?": (
        "quais os benefícios do Premium?",
        "o que ganho sendo assinante premium?",
        "Estou pensando em assinar o Premium mas quero saber antes quais vantagens ele traz, tipo frete ou promoções.",
        (
            "Vale a pena virar assinante Premium? Preciso saber o que está incluído, se tem atendimento melhor e "
            "frete grátis."
        ),
        "Um colega me indicou o plano Premium da loja. O que exatamente vem no pacote de benefícios dele?",
    ),
    "Como faço upgrade para o plano Premium?": (
        "quero virar Premium, como assino?",
        "como mudo do plano comum para o Premium?",
        (
            "Já sou cliente com conta normal e decidi migrar para o Premium. Onde clico para fazer o upgrade na "
            "minha assinatura?"
        ),
        (
            "Vi os benefícios e quero contratar o Premium agora. Qual o passo a passo nas configurações pra mudar "
            "meu plano?"
        ),
        "Tenho a conta gratuita desde o ano passado e quero passar pro plano de cima. Onde faço esse upgrade?",
    ),
    "Posso cancelar o Premium a qualquer momento?": (
        "tem fidelidade ou multa no Premium?",
        "dá pra sair do Premium quando eu quiser?",
        (
            "Estou com receio de assinar o Premium e ficar preso. Se eu quiser parar no mês seguinte, posso cancelar"
            " sem pagar multa?"
        ),
        (
            "Contratei o Premium mas minha situação financeira mudou. Posso cancelar a qualquer hora sem cobrança de"
            " multa por isso?"
        ),
        (
            "Antes de assinar, preciso saber se existe prazo mínimo de permanência no Premium ou se posso cancelar "
            "quando quiser."
        ),
    ),
    "O plano Premium tem período de teste gratuito?": (
        "tem teste grátis do Premium?",
        "posso experimentar o Premium sem pagar?",
        "Quero testar o Premium antes de pagar. Existe algum período grátis para quem nunca assinou?",
        (
            "Sou novo na loja e queria experimentar os benefícios do plano Premium por alguns dias sem custo. Vocês "
            "oferecem isso?"
        ),
        (
            "Vi um anúncio falando de uma semana grátis de Premium. Isso é verdade e vale para quem acabou de se "
            "cadastrar?"
        ),
    ),
    "Quais os valores do plano Premium?": (
        "quanto custa o Premium?",
        "preço da mensalidade do plano Premium",
        (
            "Estou querendo assinar o Premium, mas antes preciso saber quanto vai pesar no meu bolso por mês. Qual o"
            " valor?"
        ),
        "Onde consulto o preço atualizado do plano Premium? Quero comparar com o que pago de frete hoje.",
        "Preciso saber a mensalidade e o valor anual do Premium para decidir se compensa pra mim.",
    ),
    "Perco os benefícios se atrasar o pagamento do Premium?": (
        "e se eu atrasar a mensalidade do Premium?",
        "benefícios do Premium suspensos por atraso",
        (
            "Minha fatura do Premium venceu e ainda não consegui pagar. Vou perder o frete grátis e as outras "
            "vantagens enquanto isso?"
        ),
        (
            "Meu cartão deu problema e a cobrança do Premium deste mês falhou. Os benefícios continuam ativos até eu"
            " regularizar?"
        ),
        (
            "Estou sem dinheiro agora e vou pagar o Premium só na semana que vem. O que acontece com minhas "
            "vantagens nesse meio tempo?"
        ),
    ),
    "Meus dados são compartilhados com terceiros?": (
        "vocês vendem minhas informações?",
        "a loja repassa meus dados para outras empresas?",
        (
            "Antes de me cadastrar quero ter certeza de que meu nome, telefone e e-mail não vão parar na mão de "
            "empresas de marketing. Vocês compartilham esses dados?"
        ),
        (
            "Comecei a receber ligações de empresas que não conheço depois de comprar na loja. Vocês repassam meus "
            "dados pessoais para parceiros?"
        ),
        (
            "Pela LGPD, vocês podem passar minhas informações adiante sem eu autorizar? Quero entender a política de"
            " compartilhamento."
        ),
    ),
    "Como denuncio uma atividade suspeita na minha conta?": (
        "alguém invadiu minha conta",
        "como reportar acesso estranho no meu perfil?",
        (
            "Recebi um aviso de login de um lugar que nunca estive e vi pedidos que não fiz. Acho que alguém entrou "
            "na minha conta. Como denuncio isso?"
        ),
        (
            "Notei compras no meu histórico que eu não fiz. Quero reportar essa atividade suspeita no meu perfil, "
            "onde faço isso?"
        ),
        (
            "Meu perfil mostra acessos de dispositivos que não são meus. Como informo à loja que há movimentação "
            "suspeita na minha conta?"
        ),
    ),
    "Vocês armazenam os dados do meu cartão de crédito?": (
        "a loja guarda o número do meu cartão?",
        "meus dados de cartão ficam salvos com vocês?",
        (
            "Fiquei com medo de colocar o número do meu cartão no site. Vocês gravam essas informações nos seus "
            "servidores?"
        ),
        (
            "Se a loja sofrer um vazamento, meu cartão corre risco? Quero saber se os dados do cartão ficam "
            "armazenados com vocês."
        ),
        (
            "Na hora de pagar, quem processa os dados do meu cartão: a loja ou uma empresa externa? Eles ficam "
            "guardados aqui?"
        ),
    ),
    "Como faço para baixar uma cópia dos meus dados?": (
        "exportar minhas informações da conta",
        "quero receber um arquivo com tudo que vocês têm sobre mim",
        (
            "Quero uma cópia de todas as informações pessoais que a loja guarda sobre mim, tipo histórico e "
            "cadastro. Onde peço o arquivo?"
        ),
        (
            "Estou migrando de serviço e gostaria de baixar meus dados da conta em um arquivo. Existe uma opção de "
            "exportar nas configurações?"
        ),
        (
            "Pela lei de proteção de dados tenho direito de acessar o que vocês armazenam sobre mim. Como baixo isso"
            " para ver?"
        ),
    ),
    "Recebi um e-mail suspeito em nome da empresa, o que faço?": (
        "e-mail falso se passando pela loja",
        "recebi um possível golpe de phishing",
        (
            "Chegou um e-mail dizendo que sou da loja pedindo para clicar num link e atualizar meus dados de "
            "pagamento. Parece golpe, o que eu faço?"
        ),
        (
            "Recebi uma mensagem com o logo da empresa avisando que ganhei um prêmio e pedindo minha senha. Será que"
            " é de vocês? Pra onde encaminho?"
        ),
        (
            "Um e-mail estranho, com erros de português, assinado pela equipe da loja, quer que eu confirme meus "
            "dados num link. Para onde encaminho?"
        ),
    ),
    "Posso usar login social (Google/Apple) para acessar minha conta?": (
        "dá pra entrar com a conta do Google?",
        "tem login com Apple ID?",
        (
            "Não quero decorar mais uma senha. Consigo vincular minha conta da loja ao meu Gmail para entrar com um "
            "clique?"
        ),
        (
            "Uso iPhone e queria entrar na loja com minha conta da Apple em vez de digitar e-mail e senha. A loja "
            "permite isso?"
        ),
        (
            "Existe a opção de fazer login pelo Google na minha conta já existente? Onde vinculo nas configurações "
            "de segurança?"
        ),
    ),
}


def consulta_itens_sem_parafrase() -> Select[tuple[int, str, str]]:
    """Itens que ainda não têm nenhuma paráfrase: um item que já tem alguma fica como está."""
    tem_parafrase = select(FaqParafrase.id).where(FaqParafrase.faq_item_id == FaqItem.id).exists()
    return select(FaqItem.id, FaqItem.pergunta, FaqItem.resposta).where(~tem_parafrase).order_by(FaqItem.id)


async def _acrescentar_parafrases(session: AsyncSession) -> int:
    """Acrescenta, sem vetor, as paráfrases de cada item igual, letra a letra, a um par do seed e sem nenhuma paráfrase.

    Um item com a pergunta ou a resposta editada fica de fora: as paráfrases do seed foram escritas para o texto dele
    (PRD §6 F01).
    """
    pares_do_seed = {
        (pergunta, resposta): PARAFRASES_DO_SEED[pergunta]
        for _slug, _nome, itens in SEED
        for pergunta, resposta in itens
    }
    acrescentadas = 0
    for item_id, pergunta, resposta in (await session.execute(consulta_itens_sem_parafrase())).all():
        for texto in pares_do_seed.get((pergunta, resposta), ()):
            session.add(FaqParafrase(faq_item_id=item_id, texto=texto))
            acrescentadas += 1
    return acrescentadas


async def seed() -> None:
    async with async_session_maker() as session:
        result = await session.execute(select(FaqItem.id).limit(1))
        if result.first() is not None:
            print("Base de FAQ já populada, pulando seed.")
        else:
            for slug, nome, perguntas in SEED:
                categoria = Categoria(nome=nome, slug=slug)
                session.add(categoria)
                await session.flush()
                for pergunta, resposta in perguntas:
                    session.add(FaqItem(categoria_id=categoria.id, pergunta=pergunta, resposta=resposta))
            await session.flush()
            print(f"Seed concluído: {sum(len(p) for _, _, p in SEED)} perguntas em {len(SEED)} categorias.")
        acrescentadas = await _acrescentar_parafrases(session)
        await session.commit()
        print(f"Paráfrases do seed: {acrescentadas} acrescentadas.")


if __name__ == "__main__":
    asyncio.run(seed())
