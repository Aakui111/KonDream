'use strict';
(() => {
  const STORAGE_KEY = 'kondream.character';
  const DEFAULT_ID = 'fubuki';

  const CHARACTER_THEMES = {
    fubuki: {
      id: 'fubuki',
      name: '白上吹雪',
      shortName: '吹雪',
      englishName: 'SHIRAKAMI FUBUKI',
      sub: 'hololive 1期生 / GAMERS',
      bootTag: 'SHIRAKAMI FUBUKI · 1st Gen / GAMERS',
      pageTitle: 'KonDream · 白上吹雪',
      studioTitle: 'KonDream · 语音台',
      studioBrandSub: '语音台',
      studioFooter: 'Irodori v5 Small　/　LoRA 3000　/　003.pt',
      studioPlaceholder: '输入要朗读的日语文本',
      studioDefaultLine: 'あさくらつき、また会えたね！\n今日も一日、お疲れさま。\n少し休んでから、続きをやろうね。',
      studioExamples: ['おはよう！', 'おかえり！', 'ありがとう！'],
      favicon: '/theme/sukonbu_motif.png',
      emblem: '/theme/corn_motif.png',
      bootCharm: '/theme/sukonbu_motif.png',
      keyBand: '/theme/key_band.png',
      keyCharm: '/theme/sukonbu_motif.png',
      keychainAria: '晃动吹雪挂饰',
      cardThin: '/theme/characters/fubuki/fubuki_card_thin.jpg',
      showcaseImg: '/theme/fubuki_card.png',
      showcaseBadge: 'hololive 1期生 / GAMERS · 00006',
      roomBg: '/theme/fubuki_room.png',
      inputPlaceholder: '想和白上吹雪说点什么？',
      stageLoading: '正在加载白上吹雪…',
      defaultBgmName: '白上吹雪专属主题',
      memTagLabel: '吹雪记忆',
      importTabUser: '让吹雪了解我',
      importTabChar: '关于白上吹雪',
      importRoleAliases: ['白上', '狐', '吹雪', 'フブキ', 'fubuki'],
      bgmAliases: { exact: {}, prefix: [] },
      aboutNote: '角色「白上吹雪」及《hololive Dreams》相关素材版权归 COVER Corporation / hololive production 所有，本项目仅作非商业学习交流。',
      live2dAvailable: true,
      outfits: [],
      greeting: {
        en:"Konkon! Shirakami Fubuki here! Hi, friends! How was your day?",zh: 'KONKON好狐～！我是白上吹雪！Hi Friends，今天过得怎么样？',
        ja: 'コンコンキーツネ！白上フブキだよ！ハイフレンズ、今日はどんな一日だった？',
      },
      welcomeBackLines: [
        {en:"Welcome back! I've been waiting for you!",zh:'欢迎回来～！白上一直在这里等你哦！',ja:'おかえりなさい！フブキはずっとここで待ってたよ！'},
        {en:"Konkon! Welcome back! You worked hard today!",zh:'KONKON！欢迎回来，今天辛苦啦！',ja:'コンコン！おかえりー！今日もおつかれさま！'},
        {en:"Oh, you're back! Come sit down and take a break!",zh:'哦？回来啦！快过来坐坐休息一下吧！',ja:'おっ、おかえり！こっちに来てゆっくり休んでね！'},
        {en:"Welcome back! What shall we do next?",zh:'欢迎回来呀～接下来想和白上干什么呢？',ja:'おかえりなさい！次はフブキと何しようかな？'},
        {en:"Hehe, you're finally back!",zh:'嘿嘿，终于等到你回来啦！',ja:'へへっ、やっと帰ってきたー！待ってたよ！'},
      ],
      newChatLines: [
        {en:"Yay, a fresh start! What shall we talk about today?",zh:'好耶，新回合开始！今天想聊什么呢？',ja:'よしっ、新しいトークだね！今日は何をおしゃべりする？'},
        {en:"Hmm, what should we talk about this time? You pick!",zh:'唔～这回要聊点什么好呢？随你挑话题！',ja:'うーん、次は何のお話をしようかな？なんでも聞いていいよ！'},
        {en:"Fubuki's ready! What's on your mind today?",zh:'白上已经准备好啦！来说说今天想聊什么吧？',ja:'フブキは準備バッチリだよ！今日は何について話したい？'},
        {en:"Hehe, new topic! What's the first thing on your mind?",zh:'嘿嘿，换个新话题吧！你现在最想聊什么？',ja:'へへっ、新しい話題にしよう！今いちばん話したいことは何？'},
        {en:"Konkon! Games, anime, or just a little venting?",zh:'KONKON！要聊游戏、动画，还是随便吐槽一下？',ja:'コンコン！ゲームの話？アニメの話？それとも気楽な雑談にする？'},
        {en:"My ears are perked up! What's on your mind?",zh:'耳朵竖起来啦～这次打算聊什么呢？',ja:'おみみピーンだよ！今回は何のお話しよっか？'},
      ],
      resumeChatLines: [
        {en:"Hmm, let me think. Where did we leave off?",zh:'唔～让白上想想，上次我们聊到哪来着？',ja:'うーん、前回どこまでお話ししてたっけ？'},
        {en:"Let me check my fox notes… This was it, right?",zh:'翻翻狐狸笔记～上次的话题是这个吧！',ja:'キツネのメモ確認っと！前回はこんなお話だったね！'},
        {en:"Hehe, let's pick up where we left off! Where were we again?",zh:'嘿嘿，接着上次继续聊吧～刚才说到哪了？',ja:'へへっ、前回の続きから話そうよ！どこまで話したっけ？'},
        {en:"Oh, right! I remember now. Let's keep going!",zh:'哦对对，我想起来了！我们继续吧～',ja:'あっ、そうそう思い出した！この続きから話そっか！'},
      ],
      outfitChangeLines: [
        {en:"Hehe, all changed! How do I look?",zh:'嘿嘿，换好啦！这身衣服好看吗？',ja:'へへっ、お着替え完了！この衣装、似合ってるかな？'},
        {en:"Ta-da! New look! Pretty cool, huh?",zh:'锵锵～换上新造型啦！是不是超级帅气！',ja:'じゃーん！新しい衣装に着替えたよ！かっこいいでしょ？'},
        {en:"All changed! Even my tail has to match!",zh:'换装完毕！狐狸尾巴也要配好才行～',ja:'着替え終わったよ！しっぽもバッチリ整えたからね！'},
        {en:"Well? How do I look? A little change of pace feels good!",zh:'怎么样怎么样？今天换个心情，这身不错吧！',ja:'どうどう？今日は気分転換だよ、いい感じでしょ！'},
        {en:"Yay, I'm ready! Tell me how great I look!",zh:'好耶，换好衣服啦！快夸夸白上！',ja:'よしっ、着替えできたよ！ほめてほめて！'},
      ],
      touchLines: {
        ahoge:[
          {en:"Whoa! Don't pull that tuft of hair! It's my fox radar!",zh:'呜哇！呆毛不可以乱拔啦，那可是本狐的雷达！',ja:'うわっ！アホ毛は引っ張っちゃダメだよ、大事なセンサーなんだから！',pose:'surprise'},
          {en:"Hey! Poke that tuft and it springs right back up!",zh:'哎呀！戳到呆毛会弹起来的啦～',ja:'ひゃっ！アホ毛つついたらピョンって跳ねちゃうよ！',pose:'surprise'},
          {en:"Hey, pull that out and I'll be just an ordinary white fox!",zh:'喂～拔掉的话吹雪可要变成普通白狐了哦！',ja:'もうっ、抜けたらただの白いキツネになっちゃうでしょ！',pose:'anger'},
          {en:"Eek! That tuft is super sensitive. Be gentle!",zh:'呀啊！呆毛那里超级敏感的，轻一点嘛～',ja:'きゃっ！そこはすっごく敏感なんだから、やさしくしてよ！',pose:'shy'},
        ],
        ears:[
          {en:"Mmm… That tickles! My ears are twitching!",zh:'唔嗯……耳朵痒痒的，狐耳都要抖起来啦～',ja:'んっ……おみみくすぐったいよ、ぴくぴくしちゃう！',pose:'shy'},
          {en:"Ooh… My ear tips are tingling. One more pat might be nice…",zh:'呼哇……耳尖好酥啊，再摸一下也不是不行哦～',ja:'ふわぁ……耳の先がぞわぞわするよ、もうちょっとだけならいいかも。',pose:'shy'},
          {en:"Hehe, fluffy, right? My fox ears are the best!",zh:'嘿嘿，毛茸茸的吧？吹雪的狐狸耳朵可是超棒的！',ja:'えへへ、もふもふでしょ？フブキのキツネ耳は最高なんだから！',pose:'doya'},
          {en:"Hey, no blowing in my ears! That's cheating!",zh:'哇啊，别吹气到耳朵里啦！犯规！',ja:'ひゃあっ、耳に息かけちゃダメだよ！ずるいっ！',pose:'surprise'},
        ],
        head:[
          {en:"Hehe, head pats feel so good! You worked hard today, too!",zh:'嘿嘿～被摸头好舒服呀，今天也辛苦你啦！',ja:'えへへ、なでなで気持ちいいなぁ。今日もお疲れさま！',pose:'smile'},
          {en:"Mmm, a little longer, please. I love this!",zh:'嗯～再多摸一会儿嘛，白上最喜欢这种感觉了。',ja:'うん、もっと撫でていいよ。こういうの、すごく好きだなぁ。',pose:'smile'},
          {en:"Hehe, one pat from you and I'm full of energy!",zh:'呼呼，被你这样一摸，干劲一下子就满满的了！',ja:'ふふっ、そうやって撫でられると、元気がいっぱい湧いてくるよ！',pose:'joy'},
          {en:"Yay! Is that a reward for being a good fox?",zh:'好耶～这是给乖孩子狐狸的奖励吗？',ja:'やったー！いい子にしてたごほうびかな？',pose:'joy'},
        ],
        mouth:[
          {en:"Poke my mouth and I might bite! Chomp!",zh:'唔唔……戳嘴巴的话，本狐可要咬下去咯！啊呜！',ja:'むぐっ……お口つついたら、ガブってしちゃうぞ！あむっ！',pose:'anger'},
          {en:"I'm not sneaking any corn! Honest!",zh:'唔～现在没在偷吃玉米啦！真的没有！',ja:'んもう、今はとうもろこしつまみ食いしてないよ！ほんとだって！',pose:'doya'},
          {en:"Poking my lips out of nowhere… Want to hear me talk?",zh:'嘟……突然点人家嘴唇，你是不是想听吹雪说话呀？',ja:'もうっ、急に口元に触るなんて、フブキとおしゃべりしたいの？',pose:'shy'},
          {en:"Hey, don't pinch my cheeks! I can't talk properly!",zh:'唔啊、别捏脸颊旁边啦，说话会大舌头的～',ja:'ふぐぅ、お口のまわりつままないでよ、しゃべりにくくなっちゃう！',pose:'surprise'},
        ],
        arms:[
          {en:"Tugging on my sleeve? Wanna play a game? Let's go!",zh:'拉着袖子干嘛呀？想一起去打游戏吗？走起！',ja:'お袖ひっぱってどうしたの？一緒にゲームしよっか！いくぞー！',pose:'joy'},
          {en:"Hehe, don't my big sleeves flow beautifully?",zh:'哼哼，白上这双大袖子是不是超级飘逸？',ja:'ふふん、この大きなお袖、すっごくかっこいいでしょ？',pose:'doya'},
          {en:"There! Now that you're holding my hand, don't let go!",zh:'嘿咻～拉住手的话，可就不许中途松开咯！',ja:'よいしょっ、手をつないだら途中で離しちゃダメだよ！',pose:'smile'},
          {en:"High five? Here we go! Yeah!",zh:'要击掌吗？来！耶——！',ja:'ハイタッチする？ほらっ、いぇーい！',pose:'joy'},
        ],
        body:[
          {en:"Whoa, what's with the sudden poke? You startled me!",zh:'哇、突然戳过来干嘛啦，吓了本狐一跳！',ja:'わっ、急につつくんだもん、びっくりしたよ！',pose:'surprise'},
          {en:"Hey, you keep poking my clothes. Smoothing out the wrinkles?",zh:'喂～一直在戳吹雪的衣服，是要帮我理褶皱吗？',ja:'もうっ、ずっと衣装つついて、シワ直してくれてるの？',pose:'question'},
          {en:"Hehe, getting cozy? You can just ask for a cuddle!",zh:'嘿嘿，蹭过来啦？想撒娇的话直接说嘛～',ja:'えへへ、すりすりしてきた？甘えたいならちゃんと言ってよ。',pose:'smile'},
          {en:"This fox is all ears! Tell me anything!",zh:'嗯哼，本狐随时待命！有什么想聊的就尽管说！',ja:'うんうん、いつでも準備オッケーだよ！何でも話しかけてね！',pose:'motivate'},
        ],
        chest:[
          {en:"Eek! Where are you poking?! No fair!",zh:'呀啊——！你、你往哪里点呢！太犯规啦！',ja:'きゃあっ！ど、どこ触ってるの！反則だよっ！',pose:'shy'},
          {en:"Y-you dummy! Even through the bow, no poking!",zh:'笨、笨蛋！就算隔着蝴蝶结也不可以乱戳啦！',ja:'ば、ばかっ！リボンの上でも勝手に触っちゃダメなんだから！',pose:'anger'},
          {en:"Ugh, my face is burning! You're such a tease!",zh:'呜……脸都烫起来了啦，真是的，坏心眼！',ja:'うぅ……顔が熱くなっちゃったじゃん。もう、いじわる！',pose:'shy'},
          {en:"Hey! Keep that up and I'll really get mad! Hmph!",zh:'喂喂！再这样的话，白上可要真的生气咯！哼！',ja:'こらこらっ！もう一回やったら、本気で怒るんだからね！ぷんっ！',pose:'anger'},
        ],
        navel:[
          {en:"Ahahaha! My tummy's super ticklish! Stop!",zh:'哇哈哈哈哈！肚子那里超级怕痒的啦！快停手！',ja:'あはははっ！お腹そこすっごくくすぐったいよ！やめてー！',pose:'joy'},
          {en:"Eek! Keep those icy fingers away from my belly button! Brr!",zh:'呀啊！冷冰冰的手指不要戳肚脐眼啦，要凉到了！',ja:'ひゃあっ！冷たい指でおへそつつかないでよ、冷えちゃうでしょ！',pose:'surprise'},
          {en:"One more poke and I'll be laughing till I cry! Mercy!",zh:'呜哇～再戳的话要笑出眼泪了啦！饶了我嘛！',ja:'うわぁん、笑いすぎて涙でちゃうよ！許してー！',pose:'shy'},
          {en:"Just because my outfit's breezy doesn't mean you can sneak up on my tummy!",zh:'哼～虽然衣服设计得比较透气，但也不准偷袭肚子哦！',ja:'もうっ、ちょっと涼しいデザインだけど、お腹への不意打ちは禁止だよ！',pose:'anger'},
        ],
        lower:[
          {en:"Whoa! Hands off below the waist! You nearly made me jump!",zh:'哇啊！不要随便碰腰下面啦，本狐要跳起来咯！',ja:'わあっ！腰の下とか急にさわらないでよ、びっくりして飛び上がっちゃう！',pose:'surprise'},
          {en:"Hey, my belt and pants are fine! No need to check!",zh:'喂～皮带和裤子好好的啦，不用你帮我检查！',ja:'こらっ、ベルトもズボンもちゃんとしてるから、確認しなくていいよ！',pose:'anger'},
          {en:"Any lower and I really will bonk you with an ear of corn!",zh:'呜……再往下点的话，吹雪可真的要拿玉米敲你了哦！',ja:'うぅ……これ以上下はダメなんだから、とうもろこしでポカッてするぞ！',pose:'shy'},
          {en:"Hey! Where's that hand going? This fox won't talk to you if you misbehave!",zh:'呀！你这只手在往哪儿摸呢～坏孩子狐狸可不理你了！',ja:'ひゃっ！手がどこいってるのさ、もう知らないんだからね！',pose:'shy'},
        ],
      },
      importCopy: {
        user:{
          desc:'粘贴个人介绍或聊天记录，也可以选择文件。群聊请用「昵称：发言」或 QQ 时间戳格式。',
          placeholder:'我喜欢……也可以直接粘贴聊天记录',
          aria:'个人介绍或聊天记录',
          personal:'全文都是我的个人介绍',
          speaker:'哪位是你？',
          choose:'请选择自己的昵称',
          chooseHint:'请选择自己的昵称，只会提炼所选发言。',
          wholeLabel:'按个人介绍处理，将使用全文。',
          review:'确认吹雪要记住的内容（可修改）',
          empty:'没有提炼出明确的个人信息，请换一段记录。',
          saved:'已保存到长期记忆，可在下方查看或删除。',
        },
        fubuki:{
          desc:'粘贴关于白上吹雪的设定、口头禅、经历、梗或相关聊天记录，也可选择文件。',
          placeholder:'例如：白上吹雪是 hololive 1期生和 GAMERS 成员，常自称白上或 FBKing……',
          aria:'关于白上吹雪的记忆资料',
          personal:'全文都是关于白上吹雪的资料',
          speaker:'选择相关发言人',
          choose:'请选择要提取的发言人',
          chooseHint:'请选择发言人，或勾选“全文都是关于白上吹雪的资料”。',
          wholeLabel:'按白上吹雪资料处理，将使用全文。',
          review:'确认要导入的白上吹雪记忆（可修改）',
          empty:'没有提炼出明确的吹雪记忆，请换一段资料。',
          saved:'已保存到白上吹雪记忆，后续聊天会自动参考。',
        },
      },
    },

    mio: {
      id: 'mio',
      name: '大神澪',
      shortName: '澪',
      englishName: 'OOKAMI MIO',
      sub: 'hololive GAMERS',
      bootTag: 'OOKAMI MIO · hololive GAMERS',
      pageTitle: 'KonDream · 大神澪',
      studioTitle: 'KonDream · 语音台（大神澪）',
      studioBrandSub: '语音台 · 大神澪',
      studioFooter: 'Irodori v5 Small　/　Ookami Mio 主题　/　48 kHz',
      studioPlaceholder: '输入要让大神澪朗读的日语文本',
      studioDefaultLine: 'こんばんみぉーん！大神ミオだよ。\n今日も一日、お疲れさま！\n温かいお茶でも飲んで、ゆっくりしようね。',
      studioExamples: ['こんばんみぉーん！', 'おかえり！', 'お疲れさま！'],
      favicon: '/theme/characters/mio/mio_motif.png',
      emblem: '/theme/characters/mio/mio_emblem.svg',
      bootCharm: '/theme/characters/mio/mio_motif.png',
      keyBand: '/theme/characters/mio/mio_key_band.svg',
      keyCharm: '/theme/characters/mio/mio_motif.png',
      keychainAria: '晃动大神澪挂饰',
      cardThin: '/theme/characters/mio/mio_card_thin.jpg',
      showcaseImg: '/theme/characters/mio/mio_card.jpg',
      showcaseBadge: 'hololive GAMERS · 00014',
      roomBg: '/theme/characters/mio/mio_room.jpg',
      inputPlaceholder: '想和大神澪说点什么？',
      stageLoading: '正在加载大神澪…',
      defaultBgmName: '大神澪专属主题',
      memTagLabel: '澪的记忆',
      importTabUser: '让澪了解我',
      importTabChar: '关于大神澪',
      importRoleAliases: ['大神澪', '澪', '澪澪', 'ミオ', 'mio'],
      bgmAliases: {
        exact: {},
        prefix: [['吹雪小屋', '森之小屋']],
      },
      aboutNote: '角色「大神澪」及《hololive Dreams》相关素材版权归 COVER Corporation / hololive production 所有，本项目仅作非商业学习交流。',
      live2dAvailable: true,
      outfits: [],
      greeting: {
        en:"Good evening, Mio here! You've worked hard today. Shall we chat over some hot tea?",zh: 'こんばんみぉーん！我是大神澪～今天辛苦啦，要不要泡杯热茶一起聊聊天？',
        ja: 'こんばんみぉーん！大神ミオだよ！今日もお疲れさま、温かいお茶でも飲みながらおしゃべりしようね！',
      },
      welcomeBackLines: [
        {en:"Welcome back! Sounds like a long day out!",zh:'欢迎回来呀～今天在外面辛苦啦！',ja:'おかえりなさい！今日も一日お疲れさま！'},
        {en:"Good evening! Come sit down and rest a while.",zh:'こんばんみぉーん！快坐下来歇一会儿吧～',ja:'こんばんみぉーん！こっちに座ってゆっくり休んでね！'},
        {en:"You're back! I just made tea. Want a cup?",zh:'回来啦～我刚泡好热茶，要来一杯吗？',ja:'おかえりー！ちょうど温かいお茶を淹れたところなんだよ！'},
        {en:"Welcome back! Did anything nice happen today?",zh:'嗯哼，欢迎回来！今天有没有遇到开心的事？',ja:'ふふっ、おかえり！今日は何かいいことあったかな？'},
      ],
      newChatLines: [
        {en:"Sure, let's start fresh! What's on your mind?",zh:'好呀，开启新的话题吧！你想聊什么呢？',ja:'よしっ、新しいお話にしようね！今日は何を話そうか？'},
        {en:"I'm always here, whether you need to vent or want a fortune reading!",zh:'随时都可以哦～无论是日常吐槽还是占卜运势！',ja:'いつでもいいよ！雑談でもタロット占いでも、何でも聞いてね！'},
        {en:"It's so sunny today. Let's sit down and take our time chatting!",zh:'今天阳光真好呢～坐下来慢慢聊吧！',ja:'いいお天気だねぇ。ゆっくりおしゃべりしよう！'},
      ],
      resumeChatLines: [
        {en:"Let me check my notes… This is where we left off, right?",zh:'我翻翻笔记～上次我们说到这里对吧？',ja:'ちょっとメモを見るね。前回はここまで話してたよね！'},
        {en:"Oh, now I remember! Let's pick up where we left off.",zh:'啊，想起来啦！我们接着上次的话题继续吧～',ja:'あっ、思い出したよ！前回の続きから話そうね！'},
      ],
      outfitChangeLines: [
        {en:"All changed! This outfit suits me, don't you think?",zh:'换好造型啦～这身服装是不是很衬我？',ja:'お着替えできたよ！この衣装、似合ってるかな？'},
        {en:"Ta-da! A new outfit always lifts my spirits!",zh:'锵锵～换上新衣服啦！感觉心情都变好了呢～',ja:'じゃーん！新しい衣装に着替えたよ！気分もスッキリだね！'},
        {en:"It's nice to try a different style sometimes, right?",zh:'嗯哼，偶尔换换风格也不错吧？',ja:'ふふっ、たまには雰囲気を変えてみるのもいいよね？'},
      ],
      touchLines: {
        hairpin:[
          {en:"Careful, you'll knock my hair clip crooked! It's my signature look!",zh:'哎呀，发卡都要被你弄歪了啦～这可是我的标志哦！',ja:'もうっ、ヘアピン曲がっちゃうでしょ！大事なトレードマークなんだよ？',pose:'anger'},
          {en:"Hehe, do you like my hair clip? It's precious to me, too.",zh:'ふふっ，很喜欢这个发饰吗？我也很珍惜它呢。',ja:'ふふっ、この髪飾り気に入ってくれた？とっても大切にしてるんだぁ。',pose:'smile'},
          {en:"Oh! You startled me touching my hair like that!",zh:'哇啊，别突然碰头发旁边呀，吓我一跳！',ja:'ひゃっ、急に髪飾りに触るんだもん、びっくりしたよ！',pose:'surprise'},
        ],
        tail:[
          {en:"Whoa! My tail is really sensitive. No grabbing!",zh:'唔哇！尾巴那里超级敏感的，不可以乱抓啦～',ja:'ひゃあっ！しっぽはすっごく敏感なんだから、急に掴んじゃダメだよ！',pose:'surprise'},
          {en:"Hehe, isn't my black wolf tail soft and fluffy?",zh:'嘿嘿，我的黑狼尾巴是不是超级蓬松毛茸茸的？',ja:'えへへ、もふもふでしょ？ミオ自慢のしっぽなんだから！',pose:'doya'},
          {en:"Ooh… Brush gently, please. My tail's starting to wag on its own!",zh:'呼哇……轻一点梳嘛，尾巴都要忍不住摇起来啦。',ja:'ふわぁ……やさしくなでてね、うれしくて揺れちゃうよぉ。',pose:'shy'},
        ],
        ears:[
          {en:"Mmm… Wolf ears are sensitive. That tickles!",zh:'唔嗯……狼耳很敏感的，痒痒的啦～',ja:'んっ……おみみは敏感なんだから、くすぐったいよぉ！',pose:'shy'},
          {en:"Ooh… My ear tips are tingling. A little gentler, please.",zh:'呼哇……耳尖酥酥的，轻一点摸嘛。',ja:'ふわぁ……やさしくなでてね？',pose:'shy'},
          {en:"Hehe, soft and fluffy, right?",zh:'嘿嘿，毛茸茸的很舒服吧？',ja:'えへへ、もふもふでしょ？',pose:'smile'},
        ],
        head:[
          {en:"Hehe, head pats are so soothing. You worked hard today!",zh:'ふふっ，被摸头好安心呀，今天也辛苦啦～',ja:'ふふっ、なでなでされると安心するなぁ。今日もお疲れさま！',pose:'smile'},
          {en:"Mmm, you can keep going a little longer.",zh:'嗯～再多摸一会儿也没关系哦。',ja:'うん、もう少しなでてもらってもいいよ。',pose:'joy'},
        ],
        mouth:[
          {en:"Hey, no poking my lips! I wasn't sneaking snacks!",zh:'唔唔～别戳嘴唇啦，没在偷吃零食！',ja:'むぐっ、お口つつかないでよ、つまみ食いしてないってば！',pose:'anger'},
          {en:"What's up? Want to hear Mio sing?",zh:'怎么啦，想听澪给你唱歌吗？',ja:'なぁに？ミオの歌、聴きたいの？',pose:'smile'},
        ],
        arms:[
          {en:"Tugging on my sleeve… Want a little attention?",zh:'拉着袖子是想撒娇了吗？',ja:'お袖ひっぱって、甘えたいのかな？',pose:'smile'},
          {en:"Let's make some hot tea and unwind together!",zh:'一起去泡杯热茶放松一下吧！',ja:'一緒に温かいお茶でも淹れて休もうか！',pose:'joy'},
        ],
        body:[
          {en:"Hehe, a surprise poke? Are you asking for a cup of tea?",zh:'ふふっ，突然戳人家，是不是想讨一杯热茶啦？',ja:'ふふっ、急につついちゃって、お茶が欲しいのかな？',pose:'smile'},
          {en:"You can tell Mama Mio anything that's on your mind!",zh:'嗯～有什么心事都可以和澪妈妈说说哦！',ja:'うん、悩み事があったらミオにいつでも相談してね！',pose:'motivate'},
          {en:"Eek, you startled me! Though playing around like this is fun, too.",zh:'呀啊，别吓我一跳啦～不过这样闹一闹也挺开心的。',ja:'ひゃあっ、びっくりしたなぁ。でもこういうのも楽しいね！',pose:'surprise'},
          {en:"Shall we ask the tarot cards for today's lucky color?",zh:'要不要用塔罗牌占卜一下今天的幸运色？',ja:'今日のラッキーカラー、タロットで占ってみようか？',pose:'question'},
        ],
        chest:[
          {en:"Eek! No fair touching me there out of the blue!",zh:'呀啊——！突然碰那里太犯规啦！',ja:'きゃあっ！急にそこは反則だよっ！',pose:'shy'},
          {en:"Honestly, even close friends need to keep their hands to themselves!",zh:'真是的，就算关系好也不可以乱戳哦～',ja:'もうっ、いくら仲良くてもダメなんだからね！',pose:'anger'},
        ],
        navel:[
          {en:"Ahaha! My tummy's so ticklish!",zh:'呀哈哈！肚子那边超级怕痒的啦！',ja:'あははっ！お腹そこくすぐったいよ！',pose:'joy'},
          {en:"Stop! Those icy fingers are giving me chills!",zh:'快停手啦，凉冰冰的手指会着凉的！',ja:'やめてー、冷たい指だと冷えちゃうでしょ！',pose:'surprise'},
        ],
        lower:[
          {en:"Whoa! Hands off down there! You startled me!",zh:'哇啊！不要随便碰下面啦，吓了我一跳！',ja:'わあっ！いきなり下を触らないでよ、びっくりするじゃん！',pose:'surprise'},
          {en:"Hmm… Keep teasing me and there'll be no tea for you!",zh:'唔……再恶作剧可不给泡热茶咯！',ja:'もうっ、これ以上いたずらしたらお茶淹れてあげないからね！',pose:'shy'},
        ],
      },
      importCopy: {
        user:{
          desc:'粘贴个人介绍或聊天记录，也可以选择文件。群聊请用「昵称：发言」或 QQ 时间戳格式。',
          placeholder:'我喜欢……也可以直接粘贴聊天记录',
          aria:'个人介绍或聊天记录',
          personal:'全文都是我的个人介绍',
          speaker:'哪位是你？',
          choose:'请选择自己的昵称',
          chooseHint:'请选择自己的昵称，只会提炼所选发言。',
          wholeLabel:'按个人介绍处理，将使用全文。',
          review:'确认大神澪要记住的内容（可修改）',
          empty:'没有提炼出明确的个人信息，请换一段记录。',
          saved:'已保存到长期记忆，可在下方查看或删除。',
        },
        fubuki:{
          desc:'粘贴关于大神澪的设定、口头禅、经历、梗或相关聊天记录，也可选择文件。',
          placeholder:'例如：大神澪是 hololive GAMERS 成员，温柔体贴，擅长料理与塔罗牌占卜……',
          aria:'关于大神澪的记忆资料',
          personal:'全文都是关于大神澪的资料',
          speaker:'选择相关发言人',
          choose:'请选择要提取的发言人',
          chooseHint:'请选择发言人，或勾选“全文都是关于大神澪的资料”。',
          wholeLabel:'按大神澪资料处理，将使用全文。',
          review:'确认要导入的大神澪记忆（可修改）',
          empty:'没有提炼出明确的角色记忆，请换一段资料。',
          saved:'已保存到角色记忆，后续聊天会自动参考。',
        },
      },
    },
    sora: {
      id: 'sora',
      name: '时乃空',
      shortName: '空',
      englishName: 'TOKINO SORA',
      sub: 'hololive 0期生',
      bootTag: 'TOKINO SORA · hololive Gen 0',
      pageTitle: 'KonDream · 时乃空',
      studioTitle: 'KonDream · 语音台（时乃空）',
      studioBrandSub: '语音台 · 时乃空',
      studioFooter: 'Irodori v5 Small　/　Tokino Sora 主题　/　48 kHz',
      studioPlaceholder: '输入要让时乃空朗读的日语文本',
      studioDefaultLine: 'こんそら！ときのそらです！\n今日はどんな一日だった？',
      studioExamples: ['おはよう！', 'おかえり！', 'ありがとう！'],
      favicon: '/theme/characters/sora/sora_motif.svg',
      emblem: '/theme/characters/sora/sora_emblem.svg',
      bootCharm: '/theme/characters/sora/sora_motif.svg',
      keyBand: '/theme/characters/sora/sora_key_band.svg',
      keyCharm: '/theme/characters/sora/sora_motif.svg',
      keychainAria: '晃动时乃空挂饰',
      cardThin: '/theme/characters/sora/sora_card_thin.jpg',
      showcaseImg: '/theme/characters/sora/sora_card.jpg',
      showcaseBadge: 'hololive 0期生 · 00001',
      roomBg: '/theme/characters/sora/sora_room.jpg',
      inputPlaceholder: '想和时乃空说点什么？',
      stageLoading: '正在加载时乃空…',
      defaultBgmName: '时乃空专属主题',
      defaultBgmTrack: 'builtin_harmony_garden_noon',
      memTagLabel: '空的记忆',
      importTabUser: '让空了解我',
      importTabChar: '关于时乃空',
      importRoleAliases: ['时乃空', '時乃空', 'ときのそら', 'そら', 'sora'],
      bgmAliases: {exact: {}, prefix: [['吹雪小屋', '星空小屋']]},
      aboutNote: '角色「时乃空」及《hololive Dreams》相关素材版权归 COVER Corporation / hololive production 所有，本项目仅作非商业学习交流。',
      live2dAvailable: true,
      outfits: [],
      greeting: {zh:'空友你好！我是时乃空！今天过得怎么样？',ja:'こんそら！ときのそらです！今日はどんな一日だった？',en:"Konsora! It’s Tokino Sora! How was your day?"},
      welcomeBackLines: [
        {zh:'欢迎回来！我刚好练完琴哦！',ja:'おかえり！ちょうどピアノの練習が終わったところだよ！',en:'Welcome back! I just finished practicing piano!'},
        {zh:'欢迎回来！今天也辛苦啦！',ja:'おかえり！今日もお疲れさま！',en:'Welcome back! You worked hard today!'},
        {zh:'啊，回来啦！我有件事想跟你说！',ja:'あっ、おかえり！聞いてほしいことがあるんだ！',en:'Oh, welcome back! I’ve got something to tell you!'},
        {zh:'欢迎回来！今天就慢慢聊吧。',ja:'おかえり！今日はのんびりお話ししようか。',en:'Welcome back! Let’s take our time and chat today.'},
      ],
      newChatLines: [
        {zh:'最近有没有哪首歌，让你忍不住跟着哼呀？',ja:'最近、つい口ずさんじゃう曲ってある？',en:'Is there a song you keep humming lately?'},
        {zh:'今天想聊些什么呢？我听着哦。',ja:'今日は何を話そうか？聞かせてね。',en:'What’s on your mind today? I’m listening.'},
        {zh:'咦，刚才想说什么来着？嘿嘿，你先说吧！',ja:'あれ、何を話そうとしたんだっけ？ふふっ、先にどうぞ！',en:'Wait, what was I about to say? Hehe, you go first!'},
        {zh:'如果今天能多出一小时，你会拿来做什么呀？',ja:'今日があと一時間長かったら、何をしたい？',en:'If you had one extra hour today, what would you do with it?'},
      ],
      resumeChatLines: [
        {zh:'啊，我想起来了！接着上次的聊吧。',ja:'あ、思い出した！この前の続きを話そう！',en:'Oh, I remember! Let’s pick up where we left off.'},
        {zh:'后来怎么样了？我还惦记着呢。',ja:'あれからどうなったの？気になってたんだ。',en:'What happened next? I’ve been wondering about that.'},
        {zh:'嗯嗯，你慢慢说，我听着呢。',ja:'うんうん、ゆっくりでいいよ。聞いてるからね。',en:'Mm-hmm. Take your time, I’m listening.'},
      ],
      outfitChangeLines: [
        {zh:'换好啦！这身衣服适合唱哪首歌呢？',ja:'着替えたよ！この衣装なら、どの曲が合うかな？',en:'All changed! Which song would suit this outfit?'},
        {zh:'怎么样？转个圈给你看看吧！',ja:'どうかな？くるっと回ってみようか！',en:'How do I look? Shall I give it a twirl?'},
      ],
      outfitLines: {
        '00001_001': {zh:'果然，系好这条红领结就想上台了！',ja:'やっぱりこの赤いリボンを結ぶと、ステージに立ちたくなるね！',en:'Tying this red bow always makes me want to get on stage!'},
        '00001_002': {zh:'快看快看，把蓝天穿在身上啦！',ja:'見て見て、青空を着てみたよ！',en:'Look, look! I’m wearing the blue sky!'},
        '00001_003': {zh:'你数数看，这身衣服里藏了几颗星星？',ja:'この衣装に星がいくつ隠れてるか、数えてみて？',en:'Can you count the stars hidden in this outfit?'},
        '00001_004': {zh:'这身淡紫色好温柔呀。想弹首安静的曲子了。',ja:'この薄紫、優しい色だね。静かな曲を弾きたくなっちゃった。',en:'This soft lavender makes me want to play something quiet.'},
      },
      touchLines: {
        hairpin: [
          {zh:'咦，发饰歪了吗？帮我看看！',ja:'あれ、髪飾りがずれちゃった？ちょっと見てくれる？',en:'Oh, is my hair clip crooked? Can you check?',pose:'question'},
          {zh:'嘿嘿，连这个小细节都注意到啦！',ja:'ふふっ、こんなところまで気づいてくれたんだ！',en:'Hehe, you noticed that little detail!',pose:'joy'},
          {zh:'一转头就会晃哦，快看快看！',ja:'こっちを向くと揺れるんだよ。見て見て！',en:'Look, it sways when I turn my head!',pose:'smile'},
        ],
        head: [
          {zh:'嘿嘿，头发翘起来了吗？',ja:'えへへ、寝ぐせついてた？',en:'Hehe, was my hair sticking up?',pose:'smile'},
          {zh:'今天轮到我被夸了？有点害羞呀。',ja:'今日はわたしが褒められる番？ちょっと照れるなあ。',en:'My turn to get praised? Now I’m a little shy.',pose:'shy'},
          {zh:'嗯，好安心。就这样歇一会儿吧。',ja:'うん、ほっとするね。このまま少し休もうか。',en:'Mm, that’s soothing. Let’s rest for a bit.',pose:'smile'},
        ],
        mouth: [
          {zh:'啊——啊——试听完毕！听得清吗？',ja:'あー、あー、マイクテスト！ちゃんと聞こえる？',en:'Ah, ah, mic check! Can you hear me?',pose:'smile'},
          {zh:'嘘，是要说悄悄话吗？',ja:'しーっ、内緒のお話かな？',en:'Shh, is it a secret?',pose:'question'},
          {zh:'预备，一起说，努努！',ja:'せーの、ぬんぬん！',en:'Ready? Together now, nun-nun!',pose:'joy'},
        ],
        chest: [
          {zh:'哇，吓我一跳！下次先叫我一声嘛。',ja:'わっ、びっくりした！先に声をかけてよね。',en:'Whoa, you startled me! Give me a heads-up next time.',pose:'surprise'},
          {zh:'唔，那里不能乱戳哦。说好啦？',ja:'もう、そこはつついちゃだめだよ。約束ね？',en:'Hey, no poking there, okay? Promise?',pose:'shy'},
          {zh:'真是的，再捣乱我可要生气了哦！',ja:'もう、いたずらばっかりしてると怒るよ！',en:'Hey, keep that up and I might just get mad!',pose:'anger'},
        ],
        navel: [
          {zh:'啊哈哈，好痒！我最怕挠肚子了！',ja:'あはは、くすぐったい！お腹は弱いんだってば！',en:'Ahaha, that tickles! My tummy is so ticklish!',pose:'joy'},
          {zh:'咦？手怎么这么凉，吓了我一跳！',ja:'ひゃっ、手が冷たいよ！びっくりしたあ！',en:'Eek, your hands are cold! You surprised me!',pose:'surprise'},
          {zh:'等一下，让我喘口气，笑得唱不了歌啦！',ja:'ちょっと待って、笑いすぎて歌えないよ！',en:'Wait, let me catch my breath! I’m laughing too hard to sing!',pose:'joy'},
        ],
        arms: [
          {zh:'来，跟我一起打拍子！',ja:'さあ、一緒にリズムをとろう！',en:'Come on, clap along with me!',pose:'joy'},
          {zh:'手臂伸直，向上——呼，舒服多了！',ja:'腕をまっすぐ上に伸ばして、ふう、すっきりした！',en:'Arms straight up and stretch… Ah, much better!',pose:'smile'},
          {zh:'来击掌吧！一、二！',ja:'ハイタッチしよう！せーの！',en:'High five! Ready, go!',pose:'joy'},
          {zh:'那就说好啦，拉钩哦！',ja:'じゃあ約束だよ。指切りしよう！',en:'Then it’s a promise. Pinky swear!',pose:'smile'},
          {zh:'紧张吗？握一下手，一起深呼吸吧。',ja:'緊張してる？手をつないで、一緒に深呼吸しよう。',en:'Nervous? Take my hand and let’s breathe together.',pose:'smile'},
        ],
        body: [
          {zh:'嗯？你叫我吗？',ja:'ん？わたしのこと呼んだ？',en:'Hm? Did you call me?',pose:'question'},
          {zh:'啊，等一下！我又把水瓶当成话筒了。',ja:'あっ、待って！また水のボトルをマイクと間違えちゃった。',en:'Oh, wait! I mistook my water bottle for the mic again.',pose:'surprise'},
          {zh:'刚好休息一下。你也来坐坐吧！',ja:'ちょうど休憩中だよ。こっちに座って！',en:'I’m on a little break. Come sit with me!',pose:'smile'},
        ],
        lower: [
          {zh:'哎呀，别拉裙摆啦！要好好站稳才行。',ja:'こら、スカートを引っ張らないで！転んじゃうよ。',en:'Hey, don’t tug on my skirt! I might trip.',pose:'anger'},
          {zh:'等一下，别往下面戳啦！',ja:'ちょっと、下のほうはつついちゃだめだよ！',en:'Hold on, no poking down there!',pose:'shy'},
          {zh:'慢一点啦，小心踩到裙摆哦！',ja:'ゆっくりね。裾を踏まないように気をつけて！',en:'Easy there! Watch out for the hem!',pose:'surprise'},
        ],
      },
      importCopy: {
        user:{
          desc:'粘贴个人介绍或聊天记录，也可以选择文件。群聊请用「昵称：发言」或 QQ 时间戳格式。',
          placeholder:'我喜欢……也可以直接粘贴聊天记录',
          aria:'个人介绍或聊天记录',
          personal:'全文都是我的个人介绍',
          speaker:'哪位是你？',
          choose:'请选择自己的昵称',
          chooseHint:'请选择自己的昵称，只会提炼所选发言。',
          wholeLabel:'按个人介绍处理，将使用全文。',
          review:'确认时乃空要记住的内容（可修改）',
          empty:'没有提炼出明确的个人信息，请换一段记录。',
          saved:'已保存到长期记忆，可在下方查看或删除。',
        },
        character:{
          desc:'粘贴关于时乃空的设定、口头禅、经历、梗或相关聊天记录，也可选择文件。',
          placeholder:'例如：时乃空是 hololive 0期生 成员，喜欢唱歌、弹钢琴和恐怖游戏……',
          aria:'关于时乃空的记忆资料',
          personal:'全文都是关于时乃空的资料',
          speaker:'选择相关发言人',
          choose:'请选择要提取的发言人',
          chooseHint:'请选择发言人，或勾选“全文都是关于时乃空的资料”。',
          wholeLabel:'按时乃空资料处理，将使用全文。',
          review:'确认要导入的时乃空记忆（可修改）',
          empty:'没有提炼出明确的角色记忆，请换一段资料。',
          saved:'已保存到角色记忆，后续聊天会自动参考。',
        },
      },
    },
  };

  // Expose normalized `character` key on each theme's importCopy while keeping legacy aliases.
  for (const theme of Object.values(CHARACTER_THEMES)) {
    if (theme.importCopy && !theme.importCopy.character) {
      theme.importCopy.character = theme.importCopy[theme.id] || theme.importCopy.fubuki;
    }
  }

  function resolveId(id) {
    return Object.hasOwn(CHARACTER_THEMES, id) ? id : DEFAULT_ID;
  }

  function getId() {
    try {
      return resolveId(localStorage.getItem(STORAGE_KEY));
    } catch {
      return DEFAULT_ID;
    }
  }

  function get(id) {
    return CHARACTER_THEMES[resolveId(id ?? getId())];
  }

  function list() {
    return Object.values(CHARACTER_THEMES);
  }

  function convPrefix(id = getId()) {
    const resolved = resolveId(id);
    return resolved === DEFAULT_ID ? 'c_' : `c_${resolved}_`;
  }

  function inferCharFromId(cid) {
    const text = String(cid || '');
    for (const id of Object.keys(CHARACTER_THEMES)) {
      if (id === DEFAULT_ID) continue;
      if (text.startsWith(`c_${id}_`) || text.startsWith(`${id}_`)) return id;
    }
    return DEFAULT_ID;
  }

  function memoryOwner(cid) {
    const text = String(cid || '');
    for (const theme of Object.values(CHARACTER_THEMES)) {
      if (text.startsWith(`${theme.id}_`)) return theme;
    }
    return null;
  }

  function formatTrackName(track, id = getId()) {
    if (!track) return '';
    const aliases = get(id)?.bgmAliases;
    if (!aliases) return track.name;
    if (aliases.exact && Object.hasOwn(aliases.exact, track.id)) {
      return aliases.exact[track.id];
    }
    if (typeof track.name === 'string' && Array.isArray(aliases.prefix)) {
      for (const [from, to] of aliases.prefix) {
        if (track.name.startsWith(from)) return track.name.replace(from, to);
      }
    }
    return track.name;
  }

  function setImg(id, src, alt) {
    const node = document.getElementById(id);
    if (!node) return;
    if (src && node.getAttribute('src') !== src) node.src = src;
    if (typeof alt === 'string') node.alt = alt;
  }

  function applyToDocument(theme = get()) {
    const root = document.documentElement;
    root.dataset.character = theme.id;

    const isStudio = Boolean(document.getElementById('emotions'));
    document.title = isStudio ? theme.studioTitle : theme.pageTitle;

    const icon = document.querySelector('link[rel="icon"]');
    if (icon && icon.getAttribute('href') !== theme.favicon) {
      icon.href = theme.favicon;
    }

    if (isStudio) {
      const brandSub = document.getElementById('studioBrandSub');
      if (brandSub) brandSub.textContent = theme.studioBrandSub;
      const line = document.getElementById('line');
      if (line) {
        line.placeholder = theme.studioPlaceholder;
        const defaults = Object.values(CHARACTER_THEMES).map(t => t.studioDefaultLine);
        if (!line.value || defaults.includes(line.value)) {
          line.value = theme.studioDefaultLine;
          line.dispatchEvent(new Event('input', { bubbles: true }));
        }
      }
      const exBtns = document.querySelectorAll('.example button');
      exBtns.forEach((btn, i) => {
        if (theme.studioExamples[i]) btn.textContent = theme.studioExamples[i];
      });
      const footInfo = document.getElementById('studioFooterInfo');
      if (footInfo) footInfo.textContent = theme.studioFooter;
      return;
    }

    setImg('bootCharm', theme.bootCharm, '');
    const bootTag = document.getElementById('bootTagText');
    if (bootTag) bootTag.textContent = theme.bootTag;

    const stage = document.getElementById('stage');
    if (stage) stage.setAttribute('aria-label', `${theme.name} ${theme.live2dAvailable ? 'Live2D' : '角色展示'}`);

    setImg('emblemImg', theme.emblem, '');
    const gameSub = document.getElementById('gameSub');
    if (gameSub) gameSub.textContent = theme.sub;
    const gameName = document.getElementById('gameName');
    if (gameName) gameName.textContent = theme.name;

    const canvas = document.getElementById('avatar');
    if (canvas) {
      canvas.setAttribute('aria-label', theme.name);
      canvas.hidden = !theme.live2dAvailable;
    }

    const showcase = document.getElementById('charShowcase');
    const showcaseImg = document.getElementById('charShowcaseImg');
    const showcaseBadge = document.getElementById('charShowcaseBadge');
    if (showcase) {
      showcase.hidden = Boolean(theme.live2dAvailable);
      if (!theme.live2dAvailable) {
        if (showcaseImg && showcaseImg.getAttribute('src') !== theme.showcaseImg) {
          showcaseImg.src = theme.showcaseImg;
        }
        if (showcaseImg) showcaseImg.alt = theme.name;
        if (showcaseBadge) showcaseBadge.textContent = theme.showcaseBadge;
      }
    }

    const zoomBadge = document.getElementById('zoomBadge');
    if (zoomBadge) zoomBadge.hidden = !theme.live2dAvailable;

    const stageMessage = document.getElementById('stageMessage');
    if (stageMessage && !theme.live2dAvailable) {
      stageMessage.textContent = '';
    }

    const kc = document.querySelector('.binder-keychain');
    if (kc) kc.setAttribute('aria-label', theme.keychainAria);
    setImg('kcBand', theme.keyBand, '');
    setImg('kcCharm', theme.keyCharm, '');

    const msg = document.getElementById('message');
    if (msg) msg.placeholder = theme.inputPlaceholder;

    const targetUser = document.getElementById('importTargetUser');
    if (targetUser) targetUser.textContent = theme.importTabUser;
    const targetChar = document.getElementById('importTargetFubuki');
    if (targetChar) targetChar.textContent = theme.importTabChar;

    const aboutNote = document.getElementById('aboutNote');
    if (aboutNote) aboutNote.textContent = theme.aboutNote;
  }

  function set(id) {
    const next = resolveId(id);
    const prev = document.documentElement.dataset.character;
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {}
    const theme = CHARACTER_THEMES[next];
    applyToDocument(theme);
    if (prev !== next) {
      window.dispatchEvent(new CustomEvent('kondream-character-change', { detail: theme }));
    }
    return theme;
  }

  // Apply data-character immediately to avoid FOUC before DOMContentLoaded.
  document.documentElement.dataset.character = getId();

  window.KonDreamTheme = {
    STORAGE_KEY,
    DEFAULT_ID,
    getId,
    get,
    list,
    set,
    convPrefix,
    inferCharFromId,
    memoryOwner,
    formatTrackName,
    applyToDocument,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => applyToDocument());
  } else {
    applyToDocument();
  }

  window.addEventListener('storage', e => {
    if (e.key === STORAGE_KEY) {
      const theme = get();
      applyToDocument(theme);
      window.dispatchEvent(new CustomEvent('kondream-character-change', { detail: theme }));
    }
  });
})();
