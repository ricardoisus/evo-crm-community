Formato real das respostas que a página do Instagram dispara, observado na fase 0 (10/12/2026, logado no
@incon.vendas pelo homelab). Só a ESTRUTURA (chaves e tipos) é real; todos os valores são fictícios — nenhum dado
de seguidor ou perfil verdadeiro. `fake_site.py` usa estes modelos para responder como o Instagram.

- `followers_page.json`: GET /api/v1/friendships/<id>/followers/?count=12&search_surface=follow_list_page
- `profile_page_content.json`: POST /api/graphql, x-fb-friendly-name PolarisProfilePageContentQuery
- `profile_posts.json`: POST /api/graphql, x-fb-friendly-name PolarisProfilePostsQuery (1 edge de modelo)
- `direct_inbox.json`: POST /api/graphql, PolarisDirectInboxQuery (caixa de entrada, primeira página)
- `direct_inbox_page.json`: IGDThreadListProfessionalOffMsysPaginationQuery (rolagem da lista de conversas)
- `direct_requests.json`: PolarisDirectMessageRequestQuery (solicitações, pasta PENDING)
- `direct_thread_detail*.json`: IGDThreadDetailQuery (conversa; variantes com áudio, WhatsApp/avisos e resposta a story)
- `direct_message_list.json`: IGDMessageListOffMsysQuery (mensagens mais antigas da mesma conversa)

Os `direct_*` foram anonimizados por script (10/12/2026): todo texto e identificador trocado por valor falso
consistente (o mesmo valor real vira o mesmo falso, preservando "quem enviou"), datas deslocadas, listas cortadas.
