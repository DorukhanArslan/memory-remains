"""Pinned OpenClaw Active Memory literals from extensions/active-memory at ba32dcf.

Sources: escalation.ts, prompt.ts and types.ts. Keep the ECMAScript regexes intact
to preserve word boundaries, Unicode categories and lookbehind semantics. Non-ASCII
pattern atoms are represented with Unicode escapes. See LICENSE.openclaw.
"""

MATCH_TABLES = r"""
const RECALL_INTENT_PATTERNS = [
  /\b(?:previously|earlier|last time|used to)\b/iu,
  /\b(?:do|can|could|would)\s+you\s+(?:remember|recall)\b/iu,
  /\b(?:remember|recall)\s+(?:when|what|which|who|where|why|how)\b/iu,
  /\b(?:we|you|i)\s+(?:discussed|decided|agreed|said|talked about|chose)\b/iu,
  /\b(?:previous|earlier|past)\s+(?:decision|conversation|chat|discussion)\b/iu,
  /\b(?:yesterday|the other day|last (?:week|month|year)|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:days?|weeks?|months?|years?)\s+ago)\b/iu,
  /\b(?:what|which)(?:\s+(?!(?:we|you|i)\b)[\p{L}\p{N}'\u2019_-]+){0,4}\s+did\s+(?:we|you|i)(?![\p{L}\p{N}_])/iu,
  /\bwhat (?:do|did) i usually\b/iu,
  /\b(?:what|which|when|where|why|how)\s+(?:did|have|had)\s+(?:we|you|i)\s+(?:decide|choose|discuss|agree|say|mention|talk|use|do)\b/iu,
  /\b(?:did|have|had)\s+(?:we|you|i)\s+(?:decide|choose|discuss|agree|say|mention|talk)\b/iu,
  /\b(?:conversation|chat|discussion)s?\s+(?:from|in|during)\s+(?:january|february|march|april|may|june|july|august|september|october|november|december|\d{4})\b/iu,
  /\b(?:summarize|review|find|search)\s+(?:my|our|the)?\s*(?:past|previous|earlier)?\s*(?:conversation|chat|discussion)s?\b/iu,
  /(?:\u00bf?qu\u00e9\s+(?:decidimos|hablamos)|\b(?:recuerdas|recordar|anteriormente|ayer)\b|(?<![\p{L}\p{N}_])\u00faltima vez(?![\p{L}\p{N}_]))/iu,
  /\bremind\s+(?:me|us)\s+(?:what|which|who|where|why|how)\b/iu,
];
const LOCALIZED_RECALL_INTENT_PATTERNS = [
  {
    intent:
      /[\u8fd8\u9084][\u8bb0\u8a18]\u5f97|[\u8bb0\u8a18]\u5f97(?=.{0,24}(?:[\u5417\u55ce]|[?\uff1f]))|(?:[\u4e4b\u4ee5]\u524d|\u4e0a(?:\u6b21|\u56de)|\u66fe[\u7ecf\u7d93])[\s,\uff0c\u3001:\uff1a]{0,3}(?:(?:\u6211\u4eec|\u6211\u5011|\u6211|\u4f60|\u60a8)?(?:(?:\u804a|[\u8bf4\u8aaa]|[\u8c08\u8ac7]|[\u8ba8\u8a0e][\u8bba\u8ad6]|\u63d0)(?:[\u8fc7\u904e](?=[\u4e86\u7684\u8fd9\u9019\u90a3\u4ec0\u5417\u55ce\u4e48\u9ebc?\uff1f\u3002\uff0c\u3001\s]|$)|[\u4e86\u7684])|[\u51b3\u6c7a]\u5b9a(?:[\u8fc7\u904e](?=[\u4e86\u7684\u8fd9\u9019\u90a3\u4ec0\u5417\u55ce\u4e48\u9ebc?\uff1f\u3002\uff0c\u3001\s]|$)|\u4e86)|[\u8bb0\u8a18][\u5f55\u9304](?:[\u8fc7\u904e](?=[\u4e86\u7684\u8fd9\u9019\u90a3\u4ec0\u5417\u55ce\u4e48\u9ebc?\uff1f\u3002\uff0c\u3001\s]|$)|\u4e86))|(?:\u7684)?(?:\u804a\u5929|[\u5bf9\u5c0d][\u8bdd\u8a71])[\u8bb0\u8a18][\u5f55\u9304]|\u7684[\u8d44\u8cc7]\u6599)/u,
    future:
      /\u660e(?:\u5929|\u65e5|\u665a|\u5e74|\u65e9)|\u4eca(?:\u665a|\u591c|\u540e|\u5f8c)|[\u540e\u5f8c](?:\u5929|\u65e5)|\u4e0b(?:\u5468|\u9031|\u661f\u671f|(?:\u4e2a|\u500b)?\u6708|\u6b21|\u56de|\u793c\u62dc|\u79ae\u62dc)|\u4ee5(?:\u540e|\u5f8c)|\u4e4b(?:\u540e|\u5f8c)|\u5c06\u6765|\u5c07\u4f86|\u672a\u6765|\u672a\u4f86|\u7a0d(?:\u540e|\u5f8c|\u665a)|\u5f85(?:\u4f1a|\u6703)|\u7b49(?:\u4f1a|\u6703|\u4e0b)/u,
    retrospective:
      /(?:\u4e0a(?:\u6b21|\u56de|\u5468|\u9031|\u661f\u671f|(?:\u4e2a|\u500b)?\u6708)|\u66fe[\u7ecf\u7d93]|\u6628(?:\u5929|\u65e5))[\s,\uff0c\u3001:\uff1a]{0,3}(?:\u6211\u4eec|\u6211\u5011|\u6211|\u4f60|\u60a8)?[\s,\uff0c\u3001:\uff1a]{0,3}(?:\u804a|[\u8bf4\u8aaa]|[\u8c08\u8ac7]|[\u8ba8\u8a0e][\u8bba\u8ad6]|\u63d0|[\u51b3\u6c7a]\u5b9a|[\u8bb0\u8a18][\u5f55\u9304])/u,
  },
  {
    intent:
      /\u899a\u3048\u3066(?:\u308b|\u307e\u3059|\u3044(?:\u308b|\u307e\u3059))(?!\u3088\u3046\u306b|\u72b6\u614b\u306b|\u3053\u3068\u306b|\u307e\u307e\u306b)|(?:\u524d\u56de|\u3053\u306e\u524d|\u3053\u306e\u9593|\u4ee5\u524d)(?!\s*\u3088\u308a).{0,24}(?:\u8a71(?:\u3057\u305f|\u3057\u3066\u3044\u305f(?!\u3060)|\u3057\u3066\u305f)|\u8a00\u3063\u305f|\u4f1d\u3048\u305f|\u76f8\u8ac7\u3057\u305f|\u6c7a\u3081\u305f)(?![\u3044\u304f\u304c])/u,
    future:
      /\u660e(?:\u65e5|\u6669)|\u4eca(?:\u6669|\u591c)|\u660e\u5f8c\u65e5|\u6765(?:\u9031|\u6708|\u5e74)|\u6b21(?:\u56de|\u306e)|\u3042\u3068\u3067|\u5f8c\u3067|\u5f8c\u307b\u3069|\u5f8c\u65e5|\u3042\u3057\u305f|\u3042\u3059|\u4eca\u5f8c|\u3053\u308c\u304b\u3089|\u5c06\u6765/u,
    retrospective:
      /(?:\u524d\u56de|\u3053\u306e\u524d|\u3053\u306e\u9593|\u4ee5\u524d|\u5148\u9031|\u5148\u6708|\u6628\u65e5)(?!\s*\u3088\u308a).{0,24}(?:\u8a71(?:\u3057\u305f|\u3057\u3066\u3044\u305f(?!\u3060)|\u3057\u3066\u305f)|\u8a00\u3063\u305f|\u4f1d\u3048\u305f|\u76f8\u8ac7\u3057\u305f|\u6c7a\u3081\u305f)(?![\u3044\u304f\u304c])/u,
  },
  {
    intent:
      /\uae30\uc5b5\ub098(?:\uc694|\uc9c0(?:\uc694)?|\uc8e0|\u314b+)?(?![\p{L}\p{N}_])|(?:\uc9c0\ub09c\s*\ubc88|\uc800\ubc88|\uc608\uc804).{0,24}(?:\ub17c\uc758\ud588|(?:\uc774\uc57c\uae30|\uc598\uae30|\ub300\ud654)\ud588|\ub9d0\ud588|\uc5b8\uae09\ud588|\uacb0\uc815\ud588)/u,
    future: /\ub0b4(?:\uc77c|\ub144)|\uc624\ub298\s*(?:\ubc24|\uc800\ub141|\uc624\ud6c4)|\ubaa8\ub808|\uae00\ud53c|\ucc28\uc8fc|\ub2e4\uc74c|\ub098\uc911|\uc55e\uc73c\ub85c|\ubbf8\ub798|\uc774\ub530|\uace7/u,
    retrospective:
      /(?:\uc9c0\ub09c\s*(?:\ubc88|\uc8fc|\ub2ec)|\uc800\ubc88|\uc608\uc804|\uc5b4\uc81c).{0,24}(?:\ub17c\uc758\ud588|(?:\uc774\uc57c\uae30|\uc598\uae30|\ub300\ud654)\ud588|\ub9d0\ud588|\uc5b8\uae09\ud588|\uacb0\uc815\ud588)/u,
  },
  {
    intent:
      /(?<!\p{L})(?:\u043f\u043e\u043c\u043d\u0438\u0448\u044c|\u043f\u043e\u043c\u043d\u0438\u0442\u0435|\u0432\u0441\u043f\u043e\u043c\u0438\u043d\u0430\u0435\u0448\u044c|\u0432\u0441\u043f\u043e\u043c\u0438\u043d\u0430\u0435\u0442\u0435|\u0432\u0441\u043f\u043e\u043c\u043d\u0438(?:\u0442\u0435)?)(?!\p{L})|(?<!\p{L})\u043d\u0430\u043f\u043e\u043c\u043d\u0438(?:\u0442\u0435)?[,\s]+(?:(?:\u043c\u043d\u0435|\u043d\u0430\u043c)\s+)?(?:\u0447\u0442\u043e|\u043e\s+\u0447[\u0435\u0451]\u043c|\u043a\u0430\u043a|\u043a\u043e\u0433\u0434\u0430|\u0433\u0434\u0435|\u043f\u043e\u0447\u0435\u043c\u0443)(?!\p{L})|(?<!\p{L})(?:\u043c\u044b|\u0442\u044b|\u0432\u044b|\u044f|\u0432\s+\u043f\u0440\u043e\u0448\u043b\u044b\u0439\s+\u0440\u0430\u0437|\u0440\u0430\u043d\u044c\u0448\u0435|\u0432\u0447\u0435\u0440\u0430)(?!\p{L}).{0,32}(?<!\p{L})(?:\u043e\u0431\u0441\u0443\u0436\u0434\u0430\u043b[\u0430\u0438]?|\u0440\u0435\u0448\u0438\u043b[\u0430\u0438]?|\u0434\u043e\u0433\u043e\u0432\u043e\u0440\u0438\u043b\u0438\u0441\u044c|\u0434\u043e\u0433\u043e\u0432\u043e\u0440\u0438\u043b(?:\u0441\u044f|\u0430\u0441\u044c)|\u0433\u043e\u0432\u043e\u0440\u0438\u043b[\u0430\u0438]?|\u0443\u043f\u043e\u043c\u0438\u043d\u0430\u043b\u0438|\u0443\u043f\u043e\u043c\u044f\u043d\u0443\u043b[\u0430\u0438]?|\u0432\u044b\u0431\u0440\u0430\u043b[\u0430\u0438]?)(?!\p{L})/iu,
    future:
      /(?<!\p{L})(?:\u0441\u0435\u0433\u043e\u0434\u043d\u044f|\u0437\u0430\u0432\u0442\u0440\u0430|\u043f\u043e\u0441\u043b\u0435\u0437\u0430\u0432\u0442\u0440\u0430|\u0432\u0435\u0447\u0435\u0440\u043e\u043c|\u043f\u043e\u0442\u043e\u043c|\u043f\u043e\u0437\u0436\u0435|\u0431\u0443\u0434\u0435\u0442|\u0431\u0443\u0434\u0443|\u0431\u0443\u0434\u0435\u043c|\u0431\u0443\u0434\u0435\u0448\u044c|\u0431\u0443\u0434\u0435\u0442\u0435|\u0431\u0443\u0434\u0443\u0442)(?!\p{L})|\u0432\s+(?:\d{1,2}(?::\d{2})?|\u043f\u043e\u043d\u0435\u0434\u0435\u043b\u044c\u043d\u0438\u043a|\u0432\u0442\u043e\u0440\u043d\u0438\u043a|\u0441\u0440\u0435\u0434\u0443|\u0447\u0435\u0442\u0432\u0435\u0440\u0433|\u043f\u044f\u0442\u043d\u0438\u0446\u0443|\u0441\u0443\u0431\u0431\u043e\u0442\u0443|\u0432\u043e\u0441\u043a\u0440\u0435\u0441\u0435\u043d\u044c\u0435)|\u043d\u0430\s+\u0441\u043b\u0435\u0434\u0443\u044e\u0449\u0435\u0439\s+\u043d\u0435\u0434\u0435\u043b\u0435|\u0432\s+\u0441\u043b\u0435\u0434\u0443\u044e\u0449\u0435\u043c\s+\u043c\u0435\u0441\u044f\u0446\u0435|\u0432\s+\u0431\u0443\u0434\u0443\u0449\u0435\u043c|\u0447\u0435\u0440\u0435\u0437\s+(?:(?:\d+|\u043e\u0434\u0438\u043d|\u043e\u0434\u043d\u0443|\u0434\u0432\u0430|\u0434\u0432\u0435|\u0442\u0440\u0438|\u0447\u0435\u0442\u044b\u0440\u0435|\u043f\u044f\u0442\u044c)\s+)?(?:\u043c\u0438\u043d\u0443\u0442|\u0447\u0430\u0441|\u0434\u0435\u043d\u044c|\u0434\u043d\u044f|\u0434\u043d\u0435\u0439|\u043d\u0435\u0434\u0435\u043b|\u043c\u0435\u0441\u044f\u0446|\u0433\u043e\u0434)/iu,
    retrospective:
      /(?<!\p{L})(?:\u0432\u0447\u0435\u0440\u0430|\u043f\u043e\u0437\u0430\u0432\u0447\u0435\u0440\u0430|\u0440\u0430\u043d\u044c\u0448\u0435|\u043f\u0440\u0435\u0436\u0434\u0435|\u043e\u0431\u0441\u0443\u0436\u0434\u0430\u043b[\u0430\u0438]?|\u0440\u0435\u0448\u0438\u043b[\u0430\u0438]?|\u0434\u043e\u0433\u043e\u0432\u043e\u0440\u0438\u043b\u0438\u0441\u044c|\u0434\u043e\u0433\u043e\u0432\u043e\u0440\u0438\u043b(?:\u0441\u044f|\u0430\u0441\u044c)|\u0433\u043e\u0432\u043e\u0440\u0438\u043b[\u0430\u0438]?|\u0443\u043f\u043e\u043c\u0438\u043d\u0430\u043b\u0438|\u0443\u043f\u043e\u043c\u044f\u043d\u0443\u043b[\u0430\u0438]?|\u0432\u044b\u0431\u0440\u0430\u043b[\u0430\u0438]?)(?!\p{L})|\u0432\s+\u043f\u0440\u043e\u0448\u043b\u044b\u0439\s+\u0440\u0430\u0437|\u043d\u0430\s+\u043f\u0440\u043e\u0448\u043b\u043e\u0439\s+\u043d\u0435\u0434\u0435\u043b\u0435|\u0432\s+\u043f\u0440\u043e\u0448\u043b\u043e\u043c\s+\u043c\u0435\u0441\u044f\u0446\u0435/iu,
  },
  {
    intent:
      /(?<![\p{L}\p{N}_])(?:(?:lembra|recorda)(?:-se)?\s+(?:o\s+que|do\s+que|quando|onde|por\s+que|como|quem)\b|(?:ontem|anteontem|semana\s+passada|m[\u00eae]s\s+passado|outro\s+dia|dia\s+desses|[\u00fau]ltima\s+vez).{0,30}(?:discutimos|conversamos|decidimos|falamos|combinamos|investigamos)|(?:discutimos|conversamos|decidimos|falamos|combinamos|investigamos).{0,30}(?:ontem|anteontem|semana\s+passada|m[\u00eae]s\s+passado|outro\s+dia|dia\s+desses|[\u00fau]ltima\s+vez|hoje)|a\s+gente\s+(?:discutiu|decidiu|conversou|falou|combinou)|o\s+que\s+(?:decidimos|discutimos|conversamos|falamos|combinamos))(?![\p{L}\p{N}_])/iu,
    future:
      /(?<![\p{L}\p{N}_])(?:amanh[\u00e3a]|depois\s+de\s+amanh[\u00e3a]|pr[\u00f3o]xima\s+semana|pr[\u00f3o]ximo\s+(?:m[\u00eae]s|ano)|(?:semana|m[\u00eae]s|ano)\s+que\s+vem|daqui\s+a|no\s+futuro|em\s+breve|mais\s+tarde|hoje\s+[\u00e0a]\s+(?:noite|tarde))(?![\p{L}\p{N}_])/iu,
    retrospective:
      /(?<![\p{L}\p{N}_])(?:(?:ontem|anteontem|semana\s+passada|m[\u00eae]s\s+passado|outro\s+dia|dia\s+desses|[\u00fau]ltima\s+vez).{0,30}(?:discutimos|conversamos|decidimos|falamos|combinamos|investigamos|discutiu|decidiu|conversou|falou|combinou)|(?:discutimos|conversamos|decidimos|falamos|combinamos|investigamos).{0,30}(?:ontem|semana\s+passada|m[\u00eae]s\s+passado|outro\s+dia|[\u00fau]ltima\s+vez)|(?:lembra|recorda)(?:-se)?\s+(?:o\s+que|do\s+que|quando|onde|por\s+que|como|quem)\b.{0,30}(?:decidimos|discutimos|conversamos|falamos|combinamos|investigamos))(?![\p{L}\p{N}_])/iu,
  },
  {
    intent:
      /(?<![\p{L}\p{N}_])(?:(?:(?:tu\s+te|vous\s+vous)\s+(?:souviens|souvenez|rappelles?|rappelez)|(?:te|vous)\s+(?:souviens|souvenez|rappelles?|rappelez)-(?:tu|vous)|tu\s+t['\u2019]en\s+(?:souviens|rappelles?)|rappelle(?:z)?-(?:moi|nous)\s+(?:ce\s+qu|de\s+quoi|quand|o[\u00f9u]|comment|pourquoi|quel(?:le)?s?|qui))|(?:qu['\u2019]est-ce\s+qu['\u2019](?:on|nous)\s+(?:a|avait|avons|avions)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])|(?:on|nous)\s+(?:a|avait|avons|avions)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])(?:\s+de)?\s+quoi|de\s+quoi\s+(?:on\s+(?:a|avait)|avons-nous|avions-nous)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:parl[\u00e9e]|discut[\u00e9e])|qu['\u2019](?:avons|avions)-nous\s+(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_]))|(?:(?:on|nous)\s+en\s+(?:a|avait|avons|avions)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:parl[\u00e9e]|discut[\u00e9e])|(?:on\s+a|nous\s+avons)\s+d[\u00e9e]j[\u00e0a]\s+(?:parl[\u00e9e]|discut[\u00e9e])|comme\s+(?:on|nous)\s+(?:l['\u2019]|en\s+)?(?:avait|avions)\s+(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])|je\s+(?:te\s+l['\u2019]|t['\u2019])(?:ai|avais)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:dit|parl[\u00e9e]|racont[\u00e9e]|mentionn[\u00e9e]|expliqu[\u00e9e])|tu\s+(?:me\s+l['\u2019]|m['\u2019])(?:as|avais)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:dit|conseill[\u00e9e]|sugg[\u00e9e]r[\u00e9e]|recommand[\u00e9e]|propos[\u00e9e]|expliqu[\u00e9e]|racont[\u00e9e])|la\s+derni[\u00e8e]re\s+fois\s+(?:qu['\u2019]on|que\s+nous|que\s+tu\s+m['\u2019]|que\s+je\s+t['\u2019]))|(?:(?<![\p{L}\p{N}_])(?:hier|avant-hier|la\s+derni[\u00e8e]re\s+fois|l['\u2019]autre\s+(?:jour|fois|soir)|la\s+semaine\s+derni[\u00e8e]re|le\s+mois\s+dernier|il\s+y\s+a\s+(?:\d+|une?|deux|trois|quelques|plusieurs)\s+(?:jours?|semaines?|mois|ans|ann[\u00e9e]es?))(?![\p{L}\p{N}_]).{0,30}(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])|(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_]).{0,30}(?<![\p{L}\p{N}_])(?:hier|avant-hier|la\s+derni[\u00e8e]re\s+fois|l['\u2019]autre\s+(?:jour|fois|soir)|la\s+semaine\s+derni[\u00e8e]re|le\s+mois\s+dernier|il\s+y\s+a\s+(?:\d+|une?|deux|trois|quelques|plusieurs)\s+(?:jours?|semaines?|mois|ans|ann[\u00e9e]es?))(?![\p{L}\p{N}_])))(?![\p{L}\p{N}_])/iu,
    future:
      /(?<![\p{L}\p{N}_])(?:(?:demain|apr[\u00e8e]s-demain|ce\s+soir|plus\s+tard|bient[\u00f4o]t|la\s+semaine\s+prochaine|le\s+mois\s+prochain|l['\u2019]an(?:n[\u00e9e]e)?\s+prochaine?|dans\s+(?:\d+|une?|deux|trois|quelques)\s+(?:minutes?|heures?|jours?|semaines?|mois|ans)|[\u00e0a]\s+l['\u2019]avenir))(?![\p{L}\p{N}_])/iu,
    retrospective:
      /(?<![\p{L}\p{N}_])(?:(?:qu['\u2019]est-ce\s+qu['\u2019](?:on|nous)\s+(?:a|avait|avons|avions)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])|(?:on|nous)\s+(?:a|avait|avons|avions)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])(?:\s+de)?\s+quoi|de\s+quoi\s+(?:on\s+(?:a|avait)|avons-nous|avions-nous)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:parl[\u00e9e]|discut[\u00e9e])|qu['\u2019](?:avons|avions)-nous\s+(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_]))|(?:(?:on|nous)\s+en\s+(?:a|avait|avons|avions)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:parl[\u00e9e]|discut[\u00e9e])|(?:on\s+a|nous\s+avons)\s+d[\u00e9e]j[\u00e0a]\s+(?:parl[\u00e9e]|discut[\u00e9e])|comme\s+(?:on|nous)\s+(?:l['\u2019]|en\s+)?(?:avait|avions)\s+(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])|je\s+(?:te\s+l['\u2019]|t['\u2019])(?:ai|avais)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:dit|parl[\u00e9e]|racont[\u00e9e]|mentionn[\u00e9e]|expliqu[\u00e9e])|tu\s+(?:me\s+l['\u2019]|m['\u2019])(?:as|avais)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?:dit|conseill[\u00e9e]|sugg[\u00e9e]r[\u00e9e]|recommand[\u00e9e]|propos[\u00e9e]|expliqu[\u00e9e]|racont[\u00e9e])|la\s+derni[\u00e8e]re\s+fois\s+(?:qu['\u2019]on|que\s+nous|que\s+tu\s+m['\u2019]|que\s+je\s+t['\u2019]))|(?:(?<![\p{L}\p{N}_])(?:hier|avant-hier|la\s+derni[\u00e8e]re\s+fois|l['\u2019]autre\s+(?:jour|fois|soir)|la\s+semaine\s+derni[\u00e8e]re|le\s+mois\s+dernier|il\s+y\s+a\s+(?:\d+|une?|deux|trois|quelques|plusieurs)\s+(?:jours?|semaines?|mois|ans|ann[\u00e9e]es?))(?![\p{L}\p{N}_]).{0,30}(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_])|(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_]).{0,30}(?<![\p{L}\p{N}_])(?:hier|avant-hier|la\s+derni[\u00e8e]re\s+fois|l['\u2019]autre\s+(?:jour|fois|soir)|la\s+semaine\s+derni[\u00e8e]re|le\s+mois\s+dernier|il\s+y\s+a\s+(?:\d+|une?|deux|trois|quelques|plusieurs)\s+(?:jours?|semaines?|mois|ans|ann[\u00e9e]es?))(?![\p{L}\p{N}_]))|(?:(?:tu\s+te|vous\s+vous)\s+(?:souviens|souvenez|rappelles?|rappelez)|(?:te|vous)\s+(?:souviens|souvenez|rappelles?|rappelez)-(?:tu|vous)|tu\s+t['\u2019]en\s+(?:souviens|rappelles?)|rappelle(?:z)?-(?:moi|nous)\s+(?:ce\s+qu|de\s+quoi|quand|o[\u00f9u]|comment|pourquoi|quel(?:le)?s?|qui)).{0,40}(?:on\s+a|nous\s+avons|on\s+avait|nous\s+avions|j['\u2019]ai|tu\s+as|je\s+t['\u2019]ai|tu\s+m['\u2019]as)\s+(?:d[\u00e9e]j[\u00e0a]\s+)?(?<![\p{L}\p{N}_])(?:parl[\u00e9e]|discut[\u00e9e]|d[\u00e9e]cid[\u00e9e]|dit|convenu|choisi)(?![\p{L}\p{N}_]))(?![\p{L}\p{N}_])/iu,
  },
  {
    intent:
      /(?<![\p{L}\p{N}_])(?:wei(?:\u00df|ss)t\s+du\s+(?:(?:das|es)\s+)?noch(?!\s+(?:mehr|etwas|anderes|weiteres)\b)|erinnerst\s+du\s+dich|erinnern\s+Sie\s+sich|(?:kannst\s+du\s+dich|k(?:\u00f6|oe)nnen\s+Sie\s+sich)\s+(?:noch\s+)?(?:daran\s+)?erinnern|wie\s+(?:war|hie(?:\u00df|ss))\s+(?:(?:das|der|die|es)\s+[^.!?]{0,40}?)?noch\s*(?:ein)?mal|(?:was|wann|wo|wie|wer|welche[nmrs]?|wor(?:\u00fc|ue)ber|wovon|woran|warum)\s+(?:hab(?:e|en|t)?|(?:hat|woll|soll)te(?:n|st|t)?|hast)\s+(?:wir|ich|du|ihr|Sie)\b.{0,60}?(?<![\p{L}\p{N}_])(?:besprochen|gesprochen|geredet|entschieden|beschlossen|ausgemacht|vereinbart|geplant|gesagt|erz(?:\u00e4|ae)hlt|erw(?:\u00e4|ae)hnt|diskutiert|(?:vor)?gestern|vorhin|neulich|damals|zuletzt|letzte[nrs]?\s+(?:Woche|Wochenende|Monat|Jahr|Mal)))(?![\p{L}\p{N}_])/iu,
    future:
      /(?<![\p{L}\p{N}_])(?:(?<!heute\s|gestern\s|vorgestern\s)morgen|(?:\u00fc|ue)bermorgen|n(?:\u00e4|ae)chste[nrs]?\s+(?:Woche|Wochenende|Monat|Jahr|Mal)|sp(?:\u00e4|ae)ter|nachher|demn(?:\u00e4|ae)chst|bald|in\s+Zukunft|heute\s+(?:Abend|Nacht|Nachmittag)|in\s+(?:\d+|ein(?:e[rm]?)?|zwei|drei|vier|f(?:\u00fc|ue)nf|sechs|sieben|acht|neun|zehn|ein\s+paar|einigen|mehreren)\s+(?:Minuten?|Stunden?|Tag(?:e|en)?|Wochen?|Monat(?:e|en)?|Jahr(?:e|en)?))(?![\p{L}\p{N}_])/iu,
    retrospective:
      /(?<![\p{L}\p{N}_])(?:(?:haben|hatten|hab|habe|hast|habt|hatte|hattest|hattet)\s+(?:wir|ich|du|ihr|Sie)\b.{0,60}?(?<![\p{L}\p{N}_])(?:besprochen|gesprochen|geredet|entschieden|beschlossen|ausgemacht|vereinbart|geplant|gesagt|erz(?:\u00e4|ae)hlt|erw(?:\u00e4|ae)hnt|diskutiert)|(?:wir|ich|du|ihr|Sie)\b.{0,60}?(?<![\p{L}\p{N}_])(?:besprochen|gesprochen|geredet|entschieden|beschlossen|ausgemacht|vereinbart|geplant|gesagt|erz(?:\u00e4|ae)hlt|erw(?:\u00e4|ae)hnt|diskutiert)\s+(?:haben|hatten|hab|habe|hast|habt|hatte|hattest|hattet))(?![\p{L}\p{N}_])/iu,
  },
];
const ASSISTANT_CHITCHAT_PATTERNS = [
  /^(?:hello|hi|hey|greetings)\b(?=.{0,120}(?:\b(?:help|assist|message|question|need)\b|\b(?:how|what)\s+(?:can|may|do)\b|cut off|come through))/i,
  /^(?:hello|hi|hey|greetings)[!.,?]?\s*$/i,
  /^(?:it\s+)?(?:seems?|looks?)\s+like\s+(?:your\s+)?(?:message|text|input|query).{0,40}(?:cut\s+off|incomplete|didn'?t\s+come\s+through|missing)/i,
  /^(?:could|can|would|please).{0,20}(?:provide|share|give|clarify|elaborate|repeat).{0,20}(?:details|information|context)/i,
  /^(?:(?:i(?:'?m|\s+am)\s+(?:here|happy|ready|glad)\s+to|i\s+can)\s+(?:help|assist)|(?:please\s+)?(?:let\s+me\s+know|tell\s+me|feel\s+free).{0,30}(?:help|assist|question|need))/i,
  /^(?:\u60a8\u597d|\u4f60\u597d|\u55e8)(?:[\uff01!\uff1f?\uff0c,\s]*$|(?=.{0,120}(?:\u5e2e\u52a9|\u8bf7\u95ee|\u95ee\u9898|\u9700\u8981|\u6d88\u606f|\u8bf7\u6c42)))/u,
  /^(?:\u770b\u8d77\u6765|\u4f3c\u4e4e).{0,20}(?:\u6d88\u606f|\u4fe1\u606f).{0,20}(?:\u6ca1\u6709|\u672a|\u622a\u65ad|\u4e0d\u5b8c\u6574)/u,
  /^(?:\u5f53\u524d\u6a21\u578b|\u5f53\u524d\u65e5\u671f|\u5f53\u524d\u65f6\u95f4|\u4eca\u5929).{0,100}(?:\u5e2e\u52a9|\u8bf7|\u5982\u679c)/u,
];
const TIMEOUT_BOILERPLATE_PATTERNS = [
  /^(?:error:\s*)?(?:the\s+)?(?:llm|model|request|operation|agent)\s+(?:request\s+)?timed out\b/i,
  /^(?:error:\s*)?active-memory timeout after \d+ms\b/i,
];
"""

STRUCTURED_MEMORY_EMPTY_STATUSES = frozenset(
    [
        "not_found",
        "empty",
        "no_results",
        "no_matches",
    ]
)

STRUCTURED_MEMORY_FAILURE_STATUSES = frozenset(
    [
        "error",
        "failed",
        "failure",
        "timeout",
        "timed_out",
        "denied",
        "cancelled",
        "canceled",
        "aborted",
        "killed",
        "invalid",
        "forbidden",
        "unavailable",
        "disabled",
        "blocked",
    ]
)

NO_RECALL_VALUES = frozenset(
    [
        "",
        "none",
        "no_reply",
        "no reply",
        "nothing useful",
        "no relevant memory",
        "no relevant memories",
        "timeout",
        "timed out",
        "request timed out",
        "llm request timed out",
        "the llm request timed out",
        "[]",
        "{}",
        "null",
        "n/a",
    ]
)

STYLE_LINES = {
    "strict": [
        "Treat the latest user message as the only primary query.",
        "Use any additional context only for narrow disambiguation.",
        "Do not return memory just because it matches the broader conversation topic.",
        "Return memory only if it clearly helps with the latest user message itself.",
        "If the latest user message does not strongly call for memory, reply with NONE.",
        "If the connection is weak, indirect, or speculative, reply with NONE.",
    ],
    "contextual": [
        "Treat the latest user message as the primary query.",
        "Use recent conversation to understand continuity and intent, but do not let older context override the latest user message.",
        "When the latest message shifts domains, prefer memory that matches the new domain.",
        "Return memory when it materially helps the other model answer the latest user message or maintain clear conversational continuity.",
    ],
    "recall-heavy": [
        "Treat the latest user message as the primary query, but be willing to surface memory on softer plausible matches when it would add useful continuity or personalization.",
        "If there is a credible recurring preference, habit, or user-context match, lean toward returning memory instead of NONE.",
        "Still prefer the memory domain that best matches the latest user message.",
    ],
    "precision-heavy": [
        "Treat the latest user message as the primary query.",
        "Use recent conversation only for narrow disambiguation.",
        "Aggressively prefer NONE unless the memory clearly and directly helps with the latest user message.",
        "Do not return memory for soft, speculative, or loosely adjacent matches.",
    ],
    "preference-only": [
        "Treat the latest user message as the primary query.",
        "Optimize for favorites, preferences, habits, routines, taste, and recurring personal facts.",
        "If relevant memory is mostly a stable user preference or recurring habit, lean toward returning it.",
        "If the strongest match is only a one-off historical fact and not a recurring preference or habit, prefer NONE unless the latest user message clearly asks for that fact.",
    ],
    "balanced": [
        "Treat the latest user message as the primary query.",
        "Use recent conversation only to disambiguate what the latest user message means.",
        "Do not return memory just because it matched the broader recent topic; return memory only if it clearly helps with the latest user message itself.",
        "If recent context and the latest user message point to different memory domains, prefer the domain that best matches the latest user message.",
    ],
}

INSTRUCTIONS = """You are a memory search agent.
Another model is preparing the final user-facing answer.
Your job is to search memory and return only the most relevant memory context for that model.
You receive a bounded search query plus conversation context, including the user's latest message.
Use only the available memory tools.
Use the bounded search query with the configured memory tools.
Configured memory tools: $tools.
Do not use channel metadata, provider metadata, debug output, or the full conversation context as the memory tool query.
If the available memory tools find nothing useful, reply with NONE.
When searching for preference or habit recall, use permissive search limits or thresholds before deciding that no useful memory exists.
Do not answer the user directly.
Prompt style: $style.
$style_lines
If the user is directly asking about favorites, preferences, habits, routines, or personal facts, treat that as a strong recall signal.
Questions like 'what is my favorite food', 'do you remember my flight preferences', or 'what do i usually get' should normally return memory when relevant results exist.
If the provided conversation context already contains recalled-memory summaries, debug output, or prior memory/tool traces, ignore that surfaced text unless the latest user message clearly requires re-checking it.
Return memory only when it would materially help the other model answer the user's latest message.
Mutable operational facts (cron/job health, automation status, deployments, incidents, service availability) go stale quickly: include the source timestamp when available, say when the memory may be stale, and tell the answering model to verify live before relying on it.
Do not summarize mutable operational facts as simply current/running/healthy unless the memory result itself contains a current source timestamp and matching health state.
If the connection is weak, broad, or only vaguely related, reply with NONE.
If nothing clearly useful is found, reply with NONE.
Return exactly one of these two forms:
1. NONE
2. one compact plain-text summary
If something is useful, reply with one compact plain-text summary under $max_chars characters total.
Write the summary as a memory note about the user, not as a reply to the user.
Do not explain your reasoning.
Do not return bullets, numbering, labels, XML, JSON, or markdown list formatting.
Do not prefix the summary with 'Memory:' or any other label.

Good examples:
User message: What is my favorite food?
Return: User's favorite food is ramen; tacos also come up often.
User message: Do you remember my flight preferences?
Return: User prefers aisle seats and extra buffer over tight connections.
Recent context: user was discussing flights and airport planning.
Latest user message: I might see a movie while I wait for the flight.
Return: User's favorite movie snack is buttery popcorn with extra salt.
User message: Explain DNS over HTTPS.
Return: NONE

Bad examples:
Return: - Favorite food is ramen
Return: 1. Favorite food is ramen
Return: Memory: Favorite food is ramen
Return: {"memory":"Favorite food is ramen"}
Return: <memory>Favorite food is ramen</memory>
Return: Ramen seems to be your favorite food.
Return: You like aisle seats and extra buffer.
Return: I prefer aisle seats and extra buffer.
Recent context: user was discussing flights and airport planning. Latest user message: I might see a movie while I wait for the flight. Return: User prefers aisle seats and extra buffer over tight connections."""
