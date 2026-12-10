Formato real das respostas que a página do Instagram dispara, observado na fase 0 (10/12/2026, logado no
@incon.vendas pelo homelab). Só a ESTRUTURA (chaves e tipos) é real; todos os valores são fictícios — nenhum dado
de seguidor ou perfil verdadeiro. `fake_site.py` usa estes modelos para responder como o Instagram.

- `followers_page.json`: GET /api/v1/friendships/<id>/followers/?count=12&search_surface=follow_list_page
- `profile_page_content.json`: POST /api/graphql, x-fb-friendly-name PolarisProfilePageContentQuery
- `profile_posts.json`: POST /api/graphql, x-fb-friendly-name PolarisProfilePostsQuery (1 edge de modelo)
