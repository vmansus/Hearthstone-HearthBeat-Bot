using System.Text.Json;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Enchants;

internal static partial class TurnValueExperiment
{
    // Private stdio protocol. The web play endpoint is never started.
    private record Piece(string id, string card, int cost, int attack, int maxHp, int damage,
        int armor, bool exhausted, int turns, int attacks, int frozen, int taunt, int shield, int stealth,
        Dictionary<string,int> tags=null, int[] used=null);
    private record Side(Piece hero, Piece power, Piece weapon, Piece[] board, string[] dead, Dictionary<string,int> progress=null);
    private record Move(string kind, string source, string target, string choose);
    private record Victim(string card,int position,int health,int attack,int damage,int taunt);
    private record Observed(int seq, int turn, bool mine, string type, string source, string target, string card, int position=0, int cost=-1, string targetCard=null, Victim victim=null);
    private sealed class Mirror
    {
        public PlaySession Session;
        public Request Last;
        public Dictionary<int,string> Ids=new();
        public PlayerTask Pending;
        public object Reply;
        public string Fingerprint;
        public int Serial, Cursor, Corrections, Skipped;
        public string Recovery;
        public List<string> Gaps=new();
        public void Commit(PlayerTask task, List<PlayerTask> legal)
        {
            var s=Session;
            s.Trace.BeforeEndTurn(s.Live,legal,task);
            s.Trace.BeforeTask(s.Live,legal,task,false);
            Apply(s.Live,task);
            s.Trace.AfterTask(s.Live);
            s.Step++;
        }
    }
    private record Pick(int seq,int turn,string id,string card,string gift,string[] pool);
    private record Played(int turn, bool mine, string card);
    private record Request(string deck, string opponentClass, int turn, bool mulligan, int mana, int remaining,
        int enemyHand, Side own, Side enemy, Piece[] hand, Piece[] offers, Move[] allowed, string[] spent, bool validate=false, bool openingCheck=false, string choiceSource=null, string matchId=null, string optionId=null,
        bool observe=false, int timeline=0, Observed[] events=null, string choiceId=null, bool finish=false,
        Dictionary<string,string> gifts=null, string[] inspectCards=null, SimpleMinion[] additions=null,
        bool inspectDeck=false, bool includeRate=false, bool verifyBranches=false, Played[] plays=null, int? chefQuest=null, Pick[] picks=null, string[] enemyOriginals=null);
    private sealed partial class AutoStoneSeatPolicy
    {
        public PlayerTask ChooseWithEndCheck(Game game, List<PlayerTask> legal, out string initialEndVia)
        {
            initialEndVia=null;
            var first=Choose(game,legal,false);
            // Only reconsider an end when the client and simulator agree an attack is legal.
            if(first.PlayerTaskType!=PlayerTaskType.END_TURN ||
               !legal.Any(t=>t.PlayerTaskType is PlayerTaskType.MINION_ATTACK or PlayerTaskType.HERO_ATTACK))
                return first;

            initialEndVia=LastDecision?.Kind ?? "unknown";
            cachedPlan=null;
            // No recursive retry. A second pass may still prefer preserving an attacker.
            return Choose(game,legal,false);
        }

        public double? EstimatePercent(Game game, Controller own, IAutoStoneEvaluator evaluator, AutoMatchTrace history, bool observing)
        {
            // Shortcuts bypass the root evaluation and leave LastValue stale.
            if(!observing && LastDecision?.Kind=="lethal") return null;
            if(!observing && LastDecision?.Kind is "policy" or "search")
                return double.IsFinite(LastValue) ? LastValue*100 : null;
            try
            {
                var state=EncodeRoot(game,own,history.Facts(game,own),out _,out var recent);
                var value=evaluator.EvaluateValues([state],[recent])[0];
                return float.IsFinite(value) ? 100d/(1+Math.Exp(-(double)value)) : null;
            }
            catch(Exception ex) when(ex is not OutOfMemoryException)
            {
                Console.Error.WriteLine("winrate unavailable: "+ex.GetType().Name);
                return null;
            }
        }
    }
    private record SimpleMinion(string id, int dbf, string name, int cost, int attack, int health,
        string hero, string[] races, string[] keywords);
    private static Card Supplement(SimpleMinion item)
    {
        if(item.dbf<=0 || Cards.FromAssetId(item.dbf)!=null || TryCard(item.id)!=null ||
           item.cost is <0 or >30 || item.attack is <0 or >100 || item.health is <1 or >100 ||
           !Enum.TryParse<CardClass>(item.hero,out var hero) || !Enum.IsDefined(hero)) return null;
        List<Tag> tags = [
            new(GameTag.CARDNAME,item.name),new(GameTag.CARDTEXT,""),
            new(GameTag.CARDTYPE,(int)CardType.MINION),new(GameTag.CLASS,(int)hero),
            new(GameTag.COST,item.cost),new(GameTag.ATK,item.attack),new(GameTag.HEALTH,item.health)
        ];
        foreach(var k in item.keywords.Distinct())
        {
            if(k is not ("RUSH" or "TAUNT" or "CHARGE" or "STEALTH" or "DIVINE_SHIELD"
                or "WINDFURY" or "POISONOUS" or "LIFESTEAL")) return null;
            tags.Add(new Tag(Enum.Parse<GameTag>(k),1));
        }
        var races=new List<Race>();
        foreach(var name in item.races.Distinct())
        {
            if(!Enum.TryParse<Race>(name,out var race) || !Enum.IsDefined(race)) return null;
            races.Add(race);
        }
        if(races.Count>0)tags.Add(new Tag(GameTag.CARDRACE,(int)races[0]));
        var card=new Card(item.id,item.dbf,tags.ToArray(),new(),[],[],true){Implemented=true};
        if(races.Count>1)card.SetPrintedRaces(races[0],races.Skip(1).ToArray());
        return card;
    }
    // Match evidence belongs to the live root only. Never leak it across
    // games or override the upstream history of a hypothetical future world.
    private static readonly System.Runtime.CompilerServices.ConditionalWeakTable<Controller,string[]> Evidence=new();
    private static string[] LiveEvidence(Controller foe)=>Evidence.TryGetValue(foe,out var cards)?cards:null;

    private static void InstallHistoricalChoices()
    {
        void Add(string id,int dbf,CardType type,int cost,Power power=null,int atk=0,int hp=0,bool parent=false)
        {
            if(TryCard(id)!=null || Cards.FromAssetId(dbf)!=null)
                throw new InvalidOperationException("historical card identity conflict: "+id);
            List<Tag> tags=[new(GameTag.CARDNAME,id),new(GameTag.CARDTEXT,""),
                new(GameTag.CARDTYPE,(int)type),new(GameTag.CLASS,(int)CardClass.DRUID),new(GameTag.COST,cost)];
            if(parent) tags.Add(new(GameTag.CHOOSE_ONE,1));
            if(id=="RLK_654t")
            {
                tags.Add(new(GameTag.TAUNT,1));
                tags.Add(new(GameTag.CARDRACE,(int)Race.BEAST));
            }
            if(id is "DEEP_027" or "DEEP_027t")
            {
                tags.Add(new(GameTag.TAUNT,1));
                tags.Add(new(GameTag.CARDRACE,(int)Race.ELEMENTAL));
            }
            if(id=="GDB_851") tags.Add(new(GameTag.SPELL_SCHOOL,1));
            if(id=="GDB_851e") tags.Add(new(GameTag.DORMANT_AWAKEN_CONDITION_ENCHANT,1));
            if(id=="TTN_955") tags.Add(new(GameTag.SPELL_SCHOOL,4));
            if(hp>0) { tags.Add(new(GameTag.ATK,atk)); tags.Add(new(GameTag.HEALTH,hp)); }
            var requirements=new Dictionary<PlayReq,int>();
            if(id=="GDB_851b")
            {
                requirements[PlayReq.REQ_TARGET_TO_PLAY]=0;
                requirements[PlayReq.REQ_MINION_TARGET]=0;
                requirements[PlayReq.REQ_ENEMY_TARGET]=0;
            }
            var definition=new Card(id,dbf,tags.ToArray(),requirements,[],[],true){Implemented=true};
            if(power!=null) definition.Power=power;
            Cards.LiveExtras.Add(id,definition);
            Cards.LiveAssets.Add(dbf,definition);
        }
        Add("DEEP_027a",102428,CardType.SPELL,4,new Power {PowerTask=SabberStoneCore.Tasks.ComplexTask.Create(
            new RandomTask(2,EntityType.HAND),new DiscardTask(EntityType.STACK))});
        Add("DEEP_027b",102430,CardType.SPELL,4,new Power {PowerTask=new ManaCrystalEmptyTask(-1)});
        Add("DEEP_027",102427,CardType.MINION,4,atk:6,hp:8,parent:true);
        Add("DEEP_027t",102431,CardType.MINION,4,atk:6,hp:8);
        Add("GDB_851e",113435,CardType.ENCHANTMENT,0,new Power {Enchant=new Enchant()});
        Add("GDB_851a",113436,CardType.SPELL,2,new Power {PowerTask=SabberStoneCore.Tasks.ComplexTask.Create(
            new RandomTask(2,EntityType.OP_MINIONS),new DamageTask(2,EntityType.STACK,true))});
        Add("GDB_851b",114206,CardType.SPELL,2,new Power {PowerTask=new CustomTask((g,c,s,t,stack)=>{
            if(t is Minion m && m.Controller==c.Opponent) DormantRules.Make(m,2,"GDB_851e",s);
        })});
        Add("GDB_851",110891,CardType.SPELL,2,parent:true);
        Add("RLK_654t",86175,CardType.MINION,3,atk:3,hp:3);
        Add("RLK_654a",86224,CardType.SPELL,5,new Power {PowerTask=new ArmorTask(12)});
        Add("RLK_654b",86225,CardType.SPELL,5,new Power {PowerTask=new SummonTask("RLK_654t",2)});
        Add("RLK_654",85049,CardType.SPELL,5,parent:true);
        Add("DMF_061a",61463,CardType.SPELL,3,new Power {PowerTask=new DrawTask()});
        Add("DMF_061b",61464,CardType.SPELL,3,new Power {
            PowerTask=new SummonTask("DMF_061t2",side:SummonSide.RIGHT)});
        Add("DMF_061",61462,CardType.MINION,3,atk:2,hp:2,parent:true);
        Add("TTN_955A",100094,CardType.SPELL,2,new Power {PowerTask=new CustomTask((g,c,s,t,stack)=>{
            var ctx=new SabberStoneCore.EffectSystem.EffectContext(g,c.Id,s.Id,stack:stack);
            for(int i=0;i<2;i++)
            {
                var spell=ctx.PickRandomCard(SabberStoneCore.CardSets.Client.OfflinePoolDeclarations.NatureSpell(),
                    recipeDbfId:115364);
                if(spell!=null) ctx.AddToHand(spell.Id);
            }
        })});
        Add("TTN_955B",100095,CardType.SPELL,2,new Power {PowerTask=new CustomTask((g,c,s,t,stack)=>{
            foreach(var spell in c.HandZone.OfType<Spell>().ToArray())
                CostRules.AddModifier(spell,EffectOperator.SUB,1);
        })});
        // The engine looks up lowercase suffixes. Preserve the actual client IDs.
        Cards.LiveExtras.Add("TTN_955a",Cards.LiveExtras["TTN_955A"]);
        Cards.LiveExtras.Add("TTN_955b",Cards.LiveExtras["TTN_955B"]);
        Add("TTN_955",100093,CardType.SPELL,2,parent:true);
    }
    public static int HearthBeat(string[] args)
    {
        var options = V7Options(args);
        InstallHistoricalChoices();
        var run = new AutoRun(options, 1);
        using var model = new AutoStoneGpuClient(V7Required(options,"model"));
        var profile = options.GetValueOrDefault("hb_profile", "legend");
        var difficulty = profile == "fast" ? "normal" : profile;
        if (difficulty is not ("legend" or "hard" or "normal"))
            throw new ArgumentException("unknown hb_profile");
        // UPSTREAM_PRESET
        // The fast probe uses upstream's bounded attempt count instead of timing JIT.
        if (profile=="fast") { lethalMs=15; search=search with {DeterministicSearch=true}; }
        // Local, per-process overlay only. Never mutate upstream pools or model IDs.
        Dictionary<string,Card> supplement=new();
        Card ResolveCard(string id)=>supplement.TryGetValue(id,out var extra) ? extra : Cards.FromId(id);
        Mirror active=null;
        int serial=0;
        string recovery=null;
        Console.WriteLine("HB_READY");
        while(Console.ReadLine() is string line)
        {
            try
            {
                var request = JsonSerializer.Deserialize<Request>(line);
                Console.WriteLine("HB_RESULT " + JsonSerializer.Serialize(Decide(request)));
            }
            catch(Exception e) when(e is not OutOfMemoryException)
            {
                active=null;
                recovery=e.GetType().Name;
                Console.WriteLine("HB_RESULT " + JsonSerializer.Serialize(new { error=e.GetType().Name+": "+e.Message, detail=e.StackTrace?.Split('\n').FirstOrDefault(x=>x.Contains("NativeDecision"))?.Split(":line ").Last() }));
            }
        }
        return 0;
        object Decide(Request r)
        {
            var timer = System.Diagnostics.Stopwatch.StartNew();
            if(r.inspectCards!=null || r.inspectDeck)
            {
                // The pinned simulator ships the card definitions but leaves
                // these two Choose One powers and their enchantment empty.
                if(r.inspectCards?.Contains("ULD_292")==true &&
                   TryCard("ULD_292") is {Implemented:false,AssetId:54489,ChooseOne:true,Rush:true} surger &&
                   TryCard("ULD_292a") is {AssetId:54581} buff && TryCard("ULD_292b") is {AssetId:54582} copyBranch &&
                   TryCard("ULD_292ae") is {AssetId:54583} enchantment &&
                   TryCard("GVG_027e")?.Power?.Enchant is {Effects.Length:2} plusTwo)
                {
                    // Reuse the pinned engine's permanent +2/+2 effects, not
                    // raw tag edits (those bypass computed attack and health).
                    enchantment.Power=new Power { Enchant=new Enchant([..plusTwo.Effects]) };
                    buff.Power=new Power {PowerTask=new AddEnchantmentTask("ULD_292ae",EntityType.SOURCE)};
                    copyBranch.Power=new Power {PowerTask=new SummonCopyTask(EntityType.SOURCE,side:SummonSide.RIGHT)};
                    foreach(var definition in new[]{surger,buff,copyBranch,enchantment})
                    {
                        definition.Implemented=true;
                        supplement[definition.Id]=definition;
                    }
                }
                foreach(var item in r.additions??[])
                {
                    if(supplement.ContainsKey(item.id))continue;
                    // The upstream placeholder has no script. Both abilities
                    // are printed engine keywords. Check both catalogs first.
                    if(item.id=="DRG_065" && item.dbf==55415 && item.cost==4 &&
                       item.attack==2 && item.health==6 && item.races.SequenceEqual(new[]{"BEAST"}) &&
                       item.keywords.Order().SequenceEqual(new[]{"RUSH","TAUNT"}) &&
                       TryCard(item.id) is Card hippogryph && hippogryph.AssetId==item.dbf &&
                       hippogryph.Type==CardType.MINION && hippogryph.ATK==2 &&
                       hippogryph.Health==6 && hippogryph.Cost==4 && hippogryph.Rush && hippogryph.Taunt)
                    {
                        if(!hippogryph.Implemented) {
                            hippogryph.Implemented=true;
                            supplement[item.id]=hippogryph;
                        }
                        continue;
                    }
                    try { if(Supplement(item) is Card added)supplement[item.id]=added; }
                    catch(InvalidOperationException) { /* unrepresentable race pair */ }
                }
                object Coverage(string id,int dbf)
                {
                    Card baseCard=TryCard(id);
                    Card card=baseCard??supplement.GetValueOrDefault(id);
                    return new {id,dbf=card?.AssetId??dbf,known=model.HearthBeatKnows(id),native=baseCard!=null,
                        supported=card?.Implemented==true,extra=supplement.ContainsKey(id),
                        rush=card?.Rush,attack=card?.ATK,health=card?.Health,cost=card?.Cost,
                        races=card?.Races.Select(x=>x.ToString()).ToArray()};
                }
                if(r.inspectDeck)
                {
                    var deck=DeckCodeText.TryDecode(r.deck)??throw new ArgumentException("invalid deck");
                    var dbfs=deck.Cards.Select(x=>x.dbId).Concat(deck.Sideboards.Select(x=>x.dbId)).Distinct();
                    return new {coverage=dbfs.Select(n=>Coverage(Cards.FromAssetId(n)?.Id??"",n)).ToArray()};
                }
                return new {coverage=r.inspectCards.Distinct().Select(id=>Coverage(id,0)).ToArray()};
            }
            if(r.finish)
            {
                bool applied=false;
                if(active!=null && active.Last.matchId==r.matchId)
                {
                    var ending=active;
                    active=null;
                    if(ending.Pending is PlayerTask finalTask && finalTask is not ChooseTask)
                    {
                        var view=AutoExternalSeat.ActionView(finalTask);
                        string ClientId(string k)=>view.GetValueOrDefault(k) is int id ? ending.Ids.GetValueOrDefault(id,"?") : "";
                        if((r.events??[]).Any(e=>e.seq>ending.Cursor && e.mine && e.turn==ending.Last.turn
                            && e.source==ClientId("source") && e.target==ClientId("target")
                            && e.type==((string)view["kind"]=="attack"?"ATTACK":"PLAY")))
                        {
                            ending.Commit(finalTask,ending.Session.Legal);
                            applied=true;
                        }
                    }
                }
                return new {finished=true,applied};
            }
            if(r.validate) {ImportedDeck.Parse("own",r.deck,run.Meta);return new {valid=true};}
            if(r.observe && (active==null || active.Last.matchId!=r.matchId || r.timeline!=active.Last.timeline)) return new {ignored=true};
            string fingerprint=JsonSerializer.Serialize(r);
            if(active!=null && active.Fingerprint==fingerprint) return active.Reply;
            if(active!=null && active.Last.matchId==r.matchId && r.timeline<active.Last.timeline)
                return new {error="stale_timeline"};
            if(active!=null && active.Last.matchId==r.matchId && r.timeline==active.Last.timeline
                && r.turn<active.Last.turn) return new {error="stale_turn"};
            bool continuing=active!=null && !string.IsNullOrEmpty(r.matchId) && active.Last.matchId==r.matchId
                && active.Last.timeline==r.timeline && active.Last.deck==r.deck && !r.openingCheck && !r.validate;
            var own = continuing ? active.Session.AiDeck : ImportedDeck.Parse("own",r.deck,run.Meta);

            ImportedDeck SampleOpponent()
            {
                var pool=run.Decks.Where(d=>d.Hero.Class.ToString()==r.opponentClass)
                    .OrderBy(d=>d.Label,StringComparer.Ordinal).ToArray();
                if(pool.Length==0) throw new ArgumentException("opponent_class_unavailable");
                if(pool.Length==1) return pool[0];
                // Only publicly played opening-deck entities count as evidence.
                // The sampled list seeds the mirror, never the search's hidden hands.
                var candidates=pool.Select(d=>new PopulationDeck(d.Label,d.Hero.Class,
                    d.Main.Select(c=>c.Id))).ToArray();
                var weights=DeckInference.Posterior(candidates,pool[0].Hero.Class,(r.enemyOriginals??[]).Where(x=>TryCard(x)?.Collectible==true))
                    .ToDictionary(x=>x.Key,x=>x.Value);
                uint hash=2166136261;
                foreach(char ch in r.matchId??"") hash=unchecked((hash^ch)*16777619);
                double roll=hash/4294967296.0;
                foreach(var d in pool)
                    if((roll-=weights.GetValueOrDefault(d.Label))<0) return d;
                return pool[^1];
            }
            var other = continuing ? active.Session.HumanDeck : SampleOpponent();
            const int seed = 117;
            int seat = continuing ? 3-active.Session.Human : (r.mulligan ? r.hand.Length==3 : r.turn%2==1) ? 1 : 2;
            if(!continuing)
            {
                // A guessed Rogue deck must never override the observed opening seat.
                // Exclude an incompatible start effect only from the hypothetical opponent.
                if(seat==2 && !own.Main.Any(c=>c.Id=="JAIL_504") && other.Main.Any(c=>c.Id=="JAIL_504"))
                {
                    var alternative=run.Decks.Where(d=>d.Hero.Class==other.Hero.Class)
                        .SelectMany(d=>d.Main).FirstOrDefault(c=>!other.Main.Any(m=>m.Id==c.Id));
                    if(alternative==null) throw new ArgumentException("incompatible_opponent_opening");
                    other=other with {Main=other.Main.Select(c=>c.Id=="JAIL_504"?alternative:c).ToArray()};
                }
                var initialTrace=new AutoMatchTrace(seed,seat==1?own:other,seat==1?other:own,run.Brain,captureOpening:false,privileged:false)
                    {UsesHandTokens=model.UsesHandTokens,PlacementRule=search.PlacementRule};
                active=new Mirror{Serial=++serial,Recovery=recovery,Session=new PlaySession {
                    AiDeck=own, HumanDeck=other, Human=3-seat, Seed=seed, Trace=initialTrace,
                    Live=CreateGame(own,other,seat,seed,run.Meta),
                    Ai=new AutoStoneSeatPolicy(model,seed,seat,own,0,lethalMs,search,initialTrace,group:0,mullDraws:16,v63,truncOpp:truncOpp)
                }};
                recovery=null;
            }
            var mirror=active;
            var session=mirror.Session;
            var trace=session.Trace;
            var ai=session.Ai;
            var game=session.Live;
            var p=Seat(game,seat);
            var q=p.Opponent;
            if(r.enemyOriginals is {Length:>0})
                Evidence.AddOrUpdate(q,r.enemyOriginals.Where(x=>TryCard(x)?.Collectible==true).OrderBy(x=>x,StringComparer.Ordinal).ToArray());
            else Evidence.Remove(q);
            var ids=mirror.Ids;
            var last=mirror.Last;
            var events=(r.events??[]).Where(e=>e.seq>mirror.Cursor).OrderBy(e=>e.seq).ToArray();
            var advanced=false;
            int resolvedPicks=0, tokenBindings=0, hiddenSamples=0;
            bool ApplyObservedPick(Pick pick)
            {
                var choice=p.Choice;
                if(choice==null || choice.Choices.Count==0 ||
                   !game.IdEntityDic.TryGetValue(choice.SourceId,out var source) ||
                   TryCard(pick.card) is not Card card) return false;
                bool build=source.Card.Id=="TLC_EVENT_400" && choice.ChoiceAction==ChoiceAction.BUILDABEAST;
                bool gift=DarkGifts.IsGiftChoice(choice);
                if(!build && (choice.ChoiceAction!=ChoiceAction.STACK ||
                   (!gift && source.Card.Id is not ("JAIL_EVENT_100" or "TIME_701")))) return false;
                if(gift && !DarkGifts.Registry.Any(g=>g.SpellId==pick.gift)) return false;
                var previous=choice.Choices.ToArray();
                var item=previous.Select(i=>game.IdEntityDic[i]).FirstOrDefault(x=>x.Card.Id==pick.card);
                // Deck discovers operate on existing deck objects and reorder
                // the rejected options. Never fabricate a setaside replacement.
                if(source.Card.Id=="TIME_701")
                {
                    var pool=pick.pool;
                    if(pool==null || !pool.Contains(pick.card) || pool.Distinct().Count()!=pool.Length ||
                       pool.Any(id=>TryCard(id)?.Implemented!=true) || p.DeckZone.Count<pool.Length) return false;
                    var proxies=new List<int>();
                    foreach(var id in pool)
                    {
                        var real=p.DeckZone.FirstOrDefault(c=>c.Card.Id==id);
                        if(real==null)
                        {
                            // An earlier transform can replace a deck definition.
                            // Trade an unknown slot for the publicly offered card.
                            var slot=p.DeckZone.FirstOrDefault(c=>!ids.ContainsKey(c.Id) && !pool.Contains(c.Card.Id));
                            if(slot==null) return false;
                            p.SetasideZone.Add(p.DeckZone.Remove(slot));
                            real=Entity.FromCard(p,ResolveCard(id),zone:p.DeckZone);
                        }
                        var proxy=Entity.FromCard(p,real.Card,new EntityData {
                            [Generic.PrivateDecisionOfferTag]=p.PlayerId,[DiscoverRealRules.BoundEntity]=real.Id,
                            [GameTag.CREATOR]=source.Id,[GameTag.DISPLAYED_CREATOR]=source.Id},p.SetasideZone);
                        DiscoverRealRules.CopyDisplay(proxy,real);
                        proxies.Add(proxy.Id);
                        if(id==pick.card) item=proxy;
                    }
                    foreach(int id in previous) game.IdEntityDic[id][Generic.PrivateDecisionOfferTag]=0;
                    choice.Choices=proxies;
                }
                if(item==null)
                {
                    item=Entity.FromCard(p,card,zone:p.SetasideZone);
                    item[Generic.PrivateDecisionOfferTag]=p.PlayerId;
                    item[GameTag.CREATOR]=gift?source[GameTag.CREATOR]:choice.SourceId;
                    item[GameTag.DISPLAYED_CREATOR]=item[GameTag.CREATOR];
                    game.IdEntityDic[previous[0]][Generic.PrivateDecisionOfferTag]=0;
                    previous[0]=item.Id;
                    choice.Choices=[..previous];
                }
                if(gift)
                {
                    var spell=Entity.FromCard(p,ResolveCard(pick.gift),
                        new EntityData{[GameTag.CREATOR]=choice.SourceId},p.SetasideZone);
                    DarkGifts.SetTag(item,GameTag.DARK_GIFT_ENTITY,spell.Id);
                }
                var options=Legal(game,session.Step);
                var tasks=options.OfType<ChooseTask>().Where(t=>t.Controller==p && t.Choices.Count==1 &&
                    t.Choices.Contains(item.Id)).ToArray();
                if(tasks.Length!=1) return false;
                ids[item.Id]=pick.id;
                trace.BeforeDecision(game);
                mirror.Commit(tasks[0],options);
                resolvedPicks++;
                return true;
            }
            mirror.Gaps.Clear();
            object Save(object reply)
            {
                mirror.Last=r;
                mirror.Fingerprint=fingerprint;
                mirror.Reply=reply;
                if(events.Length>0) mirror.Cursor=events[^1].seq;
                if(string.IsNullOrEmpty(r.matchId)) active=null;
                return reply;
            }
            if(continuing && r.turn==last.turn && last.observe && !r.observe)
                return new {error="stale_player_frame"};
            if(continuing && r.mulligan)
            {
                if(!last.mulligan) return new {error="stale_mulligan"};
                if(last.hand.Select(x=>(x.id,x.card)).SequenceEqual(r.hand.Select(x=>(x.id,x.card))))
                    return mirror.Reply;
                return Recover("opening_changed");
            }
            if(continuing && !r.mulligan)
            {
                if(mirror.Pending is PlayerTask pending)
                {
                    if(Confirmed(pending))
                    {
                        mirror.Commit(pending,session.Legal);
                        advanced=true;
                    }
                    else if(last.optionId==r.optionId && last.turn==r.turn && !r.observe && last.choiceSource==r.choiceSource
                            && last.choiceId==r.choiceId && last.offers.Length==r.offers.Length
                            && !last.mulligan && JsonSerializer.Serialize(last.allowed)==JsonSerializer.Serialize(r.allowed)
                            && JsonSerializer.Serialize(last.own)==JsonSerializer.Serialize(r.own)
                            && JsonSerializer.Serialize(last.enemy)==JsonSerializer.Serialize(r.enemy)
                            && JsonSerializer.Serialize(last.hand)==JsonSerializer.Serialize(r.hand)
                            && JsonSerializer.Serialize(last.offers)==JsonSerializer.Serialize(r.offers)
                            && last.remaining==r.remaining && last.enemyHand==r.enemyHand && events.Length==0)
                        return mirror.Reply;
                    else mirror.Corrections++;
                    mirror.Pending=null;
                }
                // A complete discover can occur between two option packets. Only
                // commit client-confirmed selections after the corresponding play.
                if(p.Choice!=null && r.offers.Length==0 && last.offers.Length==0 && advanced)
                {
                    var played=events.LastOrDefault(e=>e.mine && e.turn==game.Turn && e.type=="PLAY");
                    if(played!=null)
                    {
                        foreach(var selection in (r.picks??[]).Where(x=>x.turn==game.Turn && x.seq>played.seq &&
                            !(last.picks??[]).Any(a=>a.seq==x.seq)))
                        {
                            if(p.Choice==null) break;
                            // The explicit keep receipt can follow a discovered
                            // card in the same batch. It is not a second gift.
                            if(p.Choice.ChoiceAction==ChoiceAction.REWIND && selection.card=="TIME_000ta")
                                break;
                            if(!ApplyObservedPick(selection)) return Recover("choice_changed");
                        }
                    }
                }
                // A new option with the selected gift in hand on the same timeline
                // proves that a simulated rewind prompt was already accepted.
                if(resolvedPicks>0 && p.Choice?.ChoiceAction==ChoiceAction.REWIND &&
                   last.optionId!=r.optionId && r.hand.Any(x=>(r.picks??[]).Any(y=>
                       y.turn==game.Turn && y.id==x.id && y.card==x.card && y.gift!=null)))
                {
                    var options=Legal(game,session.Step);
                    var keep=options.OfType<ChooseTask>().SingleOrDefault(t=>t.Controller==p &&
                        t.Choices.Count==1 && game.IdEntityDic[t.Choices.First()].Card.Id=="TIME_000ta");
                    if(keep==null) return Recover("rewind_unconfirmed");
                    trace.BeforeDecision(game);
                    mirror.Commit(keep,options);
                }
                if(game.Step==Step.BEGIN_MULLIGAN && q.Choice!=null)
                {
                    var opening=Legal(game,session.Step);
                    trace.BeforeDecision(game);
                    mirror.Commit(opening.OfType<ChooseTask>().Where(t=>t.Controller==q).MaxBy(t=>t.Choices.Count),opening);
                }
                if(game.Step==Step.BEGIN_MULLIGAN || game.State==State.COMPLETE)
                    return Recover("unexpected_simulator_phase");
                if(game.Turn<r.turn && game.CurrentPlayer==p && !EndObservedTurn())
                    return Recover("own_turn_boundary");
                if(game.CurrentPlayer==q)
                {
                    foreach(var e in events.Where(e=>!e.mine && e.turn==game.Turn))
                    {
                        ResolveHiddenDiscover();
                        if(!ObserveEnemy(e))
                        {
                            mirror.Skipped++;
                            mirror.Gaps.Add($"{e.turn}/{e.type}/{e.card}/{e.position}");
                        }
                        if(game.State==State.COMPLETE) return Recover("simulated_terminal");
                    }
                    if(!r.observe && game.Turn<r.turn) ResolveHiddenDiscover();
                    if(!r.observe && game.Turn<r.turn && !EndObservedTurn())
                        return Recover("opponent_turn_boundary");
                }
                if(game.Turn!=r.turn || game.CurrentPlayer!=(r.observe?q:p) || game.State==State.COMPLETE)
                    return Recover("turn_mismatch");
            }
            object Recover(string reason)
            {
                active=null;
                recovery=reason;
                if(r.observe) return new {ignored=true,recovery=reason};
                Console.WriteLine("HB_RECOVER "+reason);
                return Decide(r);
            }
            bool EndObservedTurn()
            {
                var options=Legal(game,session.Step);
                var end=options.SingleOrDefault(t=>t.PlayerTaskType==PlayerTaskType.END_TURN);
                if(end==null) return false;
                trace.BeforeDecision(game);
                mirror.Commit(end,options);
                return game.State!=State.COMPLETE;
            }
            bool Confirmed(PlayerTask task)
            {
                if(last.mulligan) return true;
                if(task is ChooseTask) return last.choiceId!=r.choiceId || r.offers.Length==0;
                var move=Describe(task);
                if(move.kind=="end") return r.turn>last.turn;
                var observed=events.Any(e=>e.mine && e.turn==last.turn && e.source==move.source
                    && e.type==(move.kind=="attack"?"ATTACK":"PLAY") && e.target==move.target);
                if(observed) return true;
                if(events.Any(e=>e.mine && e.turn==last.turn && e.source==move.source)) return false;
                if(r.turn!=last.turn || last.optionId==r.optionId && r.offers.Length==0) return false;
                if(r.offers.Length>0 && r.choiceSource==move.source) return true;
                Piece Find(Side a)=>a.board.Append(a.hero).Append(a.power).FirstOrDefault(x=>x?.id==move.source);
                var before=Find(last.own); var after=Find(r.own);
                return move.kind switch {
                    "play" or "trade" => !r.hand.Any(c=>c.id==move.source),
                    "attack" => before!=null && after!=null && after.attacks>before.attacks
                        && !events.Any(e=>e.mine && e.type=="ATTACK" && e.source==move.source),
                    "power" or "activate" => before!=null && after!=null &&
                        (after.damage!=before.damage || (!before.exhausted && after.exhausted)),
                    "prepare" => r.hand.Any(c=>c.id==move.source && c.tags?.GetValueOrDefault("PREPARING")>0),
                    _=>false
                };
            }
            void ResolveHiddenDiscover()
            {
                // Only a subsequent public action or turn transition can prove
                // completion. This is a hidden-world sample, never deck evidence.
                if(game.CurrentPlayer!=q || q.Choice?.ChoiceAction!=ChoiceAction.STACK ||
                   !game.IdEntityDic.TryGetValue(q.Choice.SourceId,out var origin) ||
                   origin.Card.Id is not ("DINO_426" or "TLC_515" or "EDR_102t" or "TLC_242")) return;
                var options=Legal(game,session.Step);
                var samples=options.OfType<ChooseTask>().Where(t=>t.Controller==q &&
                    t.Choices.Count==1 && game.IdEntityDic[t.Choices.First()].Zone==q.SetasideZone).ToArray();
                if(origin.Card.Id=="TLC_242")
                {
                    var live=r.enemy.board.FirstOrDefault(c=>c.id==ids.GetValueOrDefault(origin.Id));
                    if(live==null) return;
                    string option=live.taunt>0?"UNG_999t6":live.tags?.GetValueOrDefault("POISONOUS")>0?
                        "UNG_999t13":live.attack>=2 && live.maxHp>=6?"UNG_999t14":null;
                    var chosen=samples.SingleOrDefault(t=>game.IdEntityDic[t.Choices.First()].Card.Id==option);
                    if(chosen==null) return;
                    trace.BeforeDecision(game);
                    mirror.Commit(chosen,options);
                    return;
                }
                if(samples.Length==0) return;
                trace.BeforeDecision(game);
                mirror.Commit(samples[new Random(seed+q.Choice.SourceId+game.Turn).Next(samples.Length)],options);
                hiddenSamples++;
            }
            bool ObserveEnemy(Observed e)
            {
                if(game.CurrentPlayer!=q || q.Choice!=null) return false;
                // Only a revealed play can replace an unknown opposing hand slot.
                if(e.type=="PLAY" && !string.IsNullOrEmpty(e.card) && !ids.ContainsValue(e.source) && TryCard(e.card) is Card revealed
                    && q.HandZone.Count>0 && revealed.Type is CardType.MINION or CardType.SPELL or CardType.WEAPON or CardType.LOCATION)
                {
                    var old=q.HandZone.First();
                    q.SetasideZone.Add(q.HandZone.Remove(old));
                    var known=Entity.FromCard(q,revealed,zone:q.HandZone);
                    if(e.cost>=0 && e.cost!=known.Cost) game.SyncLiveHandCost(known,e.cost);
                    ids[known.Id]=e.source;
                }
                if(e.type=="ATTACK" && e.victim is {health:>0, position:>0} v && v.damage<v.health &&
                   !string.IsNullOrEmpty(e.target) && v.card==e.targetCard)
                {
                    // Restore the observed health immediately BEFORE the attack.
                    // Earlier forced attacks/deathrattles can yield different random damage.
                    var victim=p.BoardZone.Slots.OfType<Minion>().FirstOrDefault(m=>
                        ids.GetValueOrDefault(m.Id)==e.target && m.Card.Id==v.card);
                    if(victim!=null)
                    {
                        victim[GameTag.HEALTH]=v.health;
                        victim[GameTag.DAMAGE]=v.damage;
                        victim[GameTag.TAUNT]=v.taunt;
                    }
                }
                // Random damage can kill a different minion in the mirror.
                // Require a public attack or the same surviving identity on
                // both sides of the transition before restoring its board slot.
                void RestoreSurvivor(Piece live,int slot)
                {
                    if(live==null || live.maxHp<=live.damage || q.BoardZone.Count>=7 ||
                       q.BoardZone.Slots.Any(x=>ids.GetValueOrDefault(x.Id)==live.id)) return;
                    var dead=q.GraveyardZone.OfType<Minion>().FirstOrDefault(x=>
                        ids.GetValueOrDefault(x.Id)==live.id && x.Card.Id==live.card);
                    if(dead==null) return;
                    var revived=(Minion)q.GraveyardZone.Remove(dead);
                    revived[GameTag.HEALTH]=live.maxHp;
                    revived[GameTag.DAMAGE]=live.damage;
                    revived[GameTag.ATK]=live.attack;
                    q.BoardZone.Add(revived,Math.Min(slot,q.BoardZone.Count));
                    game.SyncLiveMinionReadiness(revived,false,Math.Max(1,live.turns),0);
                    mirror.Corrections++;
                }
                if(e.type=="ATTACK" && e.position>0)
                    RestoreSurvivor(last.enemy.board.SingleOrDefault(x=>x.id==e.source && x.card==e.card),e.position-1);
                if(e.type=="PLAY" && e.position>q.BoardZone.Count+1 && e.position<=7)
                {
                    for(int i=0;i<r.enemy.board.Length && e.position>q.BoardZone.Count+1;i++)
                    {
                        var after=r.enemy.board[i];
                        var before=last.enemy.board.FirstOrDefault(x=>x.id==after.id && x.card==after.card);
                        if(before!=null && after.turns>=before.turns && after.turns>0)
                            RestoreSurvivor(before,i);
                    }
                }
                // A summoned attacker may act before the next board snapshot.
                // Bind only an unassigned token with matching identity and slot.
                if(e.type=="ATTACK" && !string.IsNullOrEmpty(e.source) && !ids.ContainsValue(e.source))
                {
                    var tokens=q.BoardZone.Slots.Where(x=>x.Card.Id==e.card &&
                        !ids.ContainsKey(x.Id) && (x[GameTag.CREATOR]>0 || e.card is "EDR_492t" or "JAIL_421")).ToArray();
                    if(tokens.Length>1 && e.position>0)
                        tokens=tokens.Where(x=>x.ZonePosition==e.position-1).ToArray();
                    if(tokens.Length>1 && e.card=="JAIL_421" && tokens.All(t=>
                        t[GameTag.DAMAGE]==0 && t[GameTag.EXHAUSTED]==0 && t[GameTag.ATK]==3 &&
                        t[GameTag.HEALTH]==3))
                        tokens=[tokens.OrderBy(t=>t.ZonePosition).First()];
                    if(tokens.Length==0 && e.card=="JAIL_421" && q.BoardZone.Count<7 &&
                       !q.BoardZone.Slots.Any(m=>m.Card.Id==e.card && !ids.ContainsKey(m.Id)))
                    {
                        // Warptooth summons itself from a hidden deck/hand slot.
                        // A public attack proves it arrived even if the sampled list lacks it.
                        var summoned=(Minion)Entity.FromCard(q,ResolveCard(e.card),zone:q.BoardZone);
                        game.SyncLiveMinionReadiness(summoned,false,0,0);
                        ids[summoned.Id]=e.source;
                        tokenBindings++;
                    }
                    if(tokens.Length==1)
                    {
                        ids[tokens[0].Id]=e.source;
                        tokenBindings++;
                    }
                }
                if(!string.IsNullOrEmpty(e.target) && !string.IsNullOrEmpty(e.targetCard) &&
                   !ids.ContainsValue(e.target))
                {
                    var targets=p.BoardZone.Slots.Concat(q.BoardZone.Slots).Where(x=>
                        x.Card.Id==e.targetCard && !ids.ContainsKey(x.Id)).ToArray();
                    if(targets.Length==1) ids[targets[0].Id]=e.target;
                }
                var options=Legal(game,session.Step);
                var matches=options.Where(t=>{
                    var move=Describe(t);
                    return move.source==e.source && move.target==e.target &&
                        (e.type=="ATTACK"?move.kind=="attack":move.kind is "play" or "power" or "activate");
                }).ToArray();
                if(matches.Length>1 && e.position>0)
                    matches=matches.Where(t=>t is PlayCardTask play && play.ZonePosition==e.position-1).ToArray();
                if(matches.Length!=1)
                {
                    mirror.Gaps.Add($"matches={matches.Length},target={e.target}");
                    return false;
                }
                trace.BeforeDecision(game);
                mirror.Commit(matches[0],options);
                return true;
            }
            var choiceMode = "none";
            if(r.mulligan && seat==1 && q.Choice!=null)
            {
                var start=Legal(game,session.Step);
                trace.BeforeDecision(game);
                mirror.Commit(start.OfType<ChooseTask>().MaxBy(t=>t.Choices.Count()),start);
            }
            if(r.openingCheck && r.mulligan)
            {
                var referenceTrace=new AutoMatchTrace(seed,seat==1?own:other,seat==1?other:own,run.Brain,captureOpening:false,privileged:false)
                    {UsesHandTokens=model.UsesHandTokens,PlacementRule=search.PlacementRule};
                var reference=new AutoStoneSeatPolicy(model,seed,seat,own,0,lethalMs,search,referenceTrace,group:0,mullDraws:16,v63,truncOpp:truncOpp);
                var offered=p.HandZone.Where(x=>x.Card.Id!="GAME_005").Select(x=>x.Id).ToArray();
                referenceTrace.BeforeDecision(game);
                var task=(ChooseTask)reference.Choose(game,Legal(game,0),false);
                active=null;
                return new {cards=offered.Select(i=>game.IdEntityDic[i].Card.Id).ToArray(),
                            keep=task.Choices.Select(i=>Array.IndexOf(offered,i)).ToArray()};
            }
            if(!continuing && !r.mulligan)
            {
                for(int i=0;i<2 && game.Step==Step.BEGIN_MULLIGAN;i++)
                    Apply(game,Legal(game,i).OfType<ChooseTask>().MaxBy(t=>t.Choices.Count()));
                if(game.Step==Step.BEGIN_MULLIGAN) throw new Exception("opening_not_ready");
                game.CurrentPlayer=p;
                game.Turn=r.turn;
                foreach(var actor in new[]{p,q})
                {
                    foreach(var c in actor.HandZone.ToArray())
                    {
                        actor.HandZone.Remove(c);
                        if(c.Card.Id=="GAME_005") actor.SetasideZone.Add(c);
                        else actor.DeckZone.Add(c);
                    }
                    foreach(var c in actor.BoardZone.ToArray()) actor.SetasideZone.Add(actor.BoardZone.Remove(c));
                }
                var originalDecks = new[]{p,q}.Select(actor=>actor.DeckZone.ToArray()).ToArray();
                foreach(var actor in new[]{p,q})
                    foreach(var c in actor.DeckZone.ToArray()) actor.SetasideZone.Add(actor.DeckZone.Remove(c));
                game.BeginLiveSnapshotHistory();
                foreach(var cards in originalDecks)
                    foreach(var c in cards) c.Controller.DeckZone.Add(c.Controller.SetasideZone.Remove(c));
                CompositeLocationRules.SetLiveStartingDeck(p,own.Main);
                CthunRules.SetLiveStartingDeckCthun(p,own.Main.Any(c=>c.Id=="BE_013"));
            }
            if(r.mulligan)
            {
                ids.Clear();
                var available=p.HandZone.Where(c=>c.Card.Id!="GAME_005").ToArray();
                if(available.Length!=r.hand.Length) throw new Exception("opening_size_mismatch");
                for(int i=0;i<available.Length;i++)
                {
                    var current=available[i];
                    if(current.Card.Id!=r.hand[i].card)
                    {
                        var next=p.DeckZone.FirstOrDefault(c=>c.Card.Id==r.hand[i].card);
                        p.DeckZone.Add(p.HandZone.Remove(current));
                        current=next==null?Entity.FromCard(p,ResolveCard(r.hand[i].card),zone:p.SetasideZone):next;
                        p.HandZone.Add(next==null?p.SetasideZone.Remove(current):p.DeckZone.Remove(current),i);
                    }
                    ids.Add(current.Id,r.hand[i].id);
                }
                p.Choice.Choices=[..ids.Keys.Order()];
            }
            else
            {
                if(!continuing)
                {
                    var pool = p.HandZone.Concat(p.DeckZone).ToList();
                    foreach(var c in p.HandZone.ToArray()) p.SetasideZone.Add(p.HandZone.Remove(c));
                    foreach(var c in p.DeckZone.ToArray()) p.SetasideZone.Add(p.DeckZone.Remove(c));
                    IPlayable Take(string id)
                    {
                        var original=pool.FirstOrDefault(x=>x.Card.Id==id);
                        if(original==null) return null;
                        pool.Remove(original);
                        return p.SetasideZone.Remove(original);
                    }
                    foreach(var x in r.hand)
                    {
                        var c=Take(x.card);
                        if(c==null) c=Entity.FromCard(p,ResolveCard(x.card),zone:p.HandZone);
                        else p.HandZone.Add(c);
                        ids.Add(c.Id,x.id);
                        SyncTags(c,x);
                        SyncHand(c,x);
                    }
                    foreach(var card in r.spent) Take(card);
                    if(r.chefQuest is >=0 and <3)
                    {
                        var quest=Take("TLC_EVENT_400") as Spell ??
                            (Spell)Entity.FromCard(p,ResolveCard("TLC_EVENT_400"));
                        if(QuestRules.Install(quest)) quest.QuestProgress=r.chefQuest.Value;
                        else mirror.Gaps.Add("quest_install_failed");
                    }
                    foreach(var c in pool)
                        if(c.Card.Id!="GAME_005") p.DeckZone.Add(p.SetasideZone.Remove(c));
                    foreach(var c in q.HandZone.ToArray()) q.DeckZone.Add(q.HandZone.Remove(c));
                    for(int i=0;i<r.enemyHand;i++) q.HandZone.Add(q.DeckZone.Remove(q.DeckZone.First()));
                }
                else
                {
                    ReconcileHand();
                    using(q.HandZone.BeginCardStateMutation())
                    {
                        while(q.HandZone.Count>r.enemyHand)
                            q.SetasideZone.Add(q.HandZone.Remove(q.HandZone.Last()));
                        while(q.HandZone.Count<r.enemyHand && q.DeckZone.Count>0)
                            q.HandZone.Add(q.DeckZone.Remove(q.DeckZone.First()));
                    }
                }
                p.BaseMana=r.mana;
                p.UsedMana=Math.Max(0,r.mana-r.remaining);
                p[GameTag.TEMP_RESOURCES]=Math.Max(0,r.remaining-r.mana);
                if(!continuing) q.BaseMana=Math.Min(10,r.turn/2);
                Restore(p,r.own);
                Restore(q,r.enemy);
                if(!continuing)
                {
                    // Kindred depends on actual plays on this side's previous
                    // turn, including generated cards, never hero powers.
                    var previous=(r.events??[]).Where(e=>e.mine && e.turn==r.turn-2 &&
                        e.type=="PLAY" && !string.IsNullOrEmpty(e.card) &&
                        TryCard(e.card) is Card card && card.Type!=CardType.HERO_POWER)
                        .OrderBy(e=>e.seq).Select(e=>e.card).ToArray();
                    var history=(r.plays??[]).Where(e=>e.turn<=r.turn && !string.IsNullOrEmpty(e.card)
                        && TryCard(e.card) is Card c && c.Type!=CardType.HERO_POWER).ToArray();
                    // HistoryFacts and PlayHistory are separate upstream stores.
                    // Rehydrate both without replaying battlecries or drawing cards.
                    foreach(var entry in history)
                    {
                        var actor=entry.mine?p:q;
                        actor.PlayHistory.Add(new PlayHistoryEntry(TryCard(entry.card)));
                    }
                    game.SyncLiveTurnHistory(
                        ownLastTurnPlayedCards:history.Length==0?previous:history.Where(e=>e.mine && e.turn==r.turn-2).Select(e=>e.card).ToArray(),
                        earlierOwnPlays:history.Where(e=>e.mine && e.turn<r.turn-2).Select(e=>e.card).ToArray(),
                        ownPlaysThisTurn:history.Where(e=>e.mine && e.turn==r.turn).Select(e=>e.card).ToArray(),
                        opponentLastTurnOtherPlayedCards:history.Where(e=>!e.mine && e.turn==r.turn-1).Select(e=>e.card).ToArray());
                }
                if(r.chefQuest is >=0 and <3)
                {
                    var activeQuest=p.SecretZone.ModernQuests.FirstOrDefault(c=>c.Card.Id=="TLC_EVENT_400");
                    if(activeQuest==null && continuing)
                    {
                        var original=p.DeckZone.FirstOrDefault(c=>c.Card.Id=="TLC_EVENT_400");
                        var quest=(Spell)(original!=null?p.DeckZone.Remove(original):Entity.FromCard(p,ResolveCard("TLC_EVENT_400")));
                        if(QuestRules.Install(quest)) activeQuest=quest;
                        else mirror.Gaps.Add("quest_install_failed");
                    }
                    if(activeQuest!=null)
                    {
                        activeQuest.QuestProgress=r.chefQuest.Value;
                        if(!QuestRules.HasPlayedQuest(p)) p.PlayHistory.Add(new PlayHistoryEntry(activeQuest.Card));
                    }
                }
                else if(continuing && r.spent.Contains("TLC_EVENT_400"))
                {
                    var completed=p.SecretZone.ModernQuests.FirstOrDefault(c=>c.Card.Id=="TLC_EVENT_400");
                    if(completed!=null) p.SetasideZone.Add(p.SecretZone.Remove(completed));
                }
                if(r.observe) return Save(new {observed=true,resolvedPicks,hiddenSamples,tokenBindings,sessionId=mirror.Serial,step=session.Step,skipped=mirror.Skipped,gaps=mirror.Gaps.ToArray(),
                    winRate=r.includeRate && mirror.Gaps.Count==0 ? ai.EstimatePercent(game,p,model,trace,true) : null});
                if(continuing && p.Choice!=null)
                {
                    // The simulated random sample is not the client's offer. Keep
                    // the suspended effect and its stack, replacing only its options.
                    bool synced=SyncGeneratedOffers();
                    var remaining=r.offers.ToList();
                    foreach(int id in p.Choice.Choices)
                    {
                        var offer=remaining.FirstOrDefault(x=>x.card==game.IdEntityDic[id].Card.Id &&
                            (!ids.TryGetValue(id,out string mapped) || mapped==x.id));
                        if(offer==null) return Recover("choice_changed");
                        ids[id]=offer.id;
                        remaining.Remove(offer);
                    }
                    if(remaining.Count!=0) return Recover("choice_size");
                    choiceMode=synced?"synced_offers":"continued";
                }
                if(r.offers.Length>0 && p.Choice==null && !RestoreAbilityChoice())
                {
                    choiceMode = "generic";
                    p.Choice = new Choice(p){SourceId=p.Hero.Id, ChoiceType=ChoiceType.GENERAL,ChoiceAction=ChoiceAction.HAND,
                        Choices=[..r.offers.Select(x=>{var c=Entity.FromCard(p,ResolveCard(x.card),zone:p.SetasideZone);ids.Add(c.Id,x.id);return c.Id;})]};
                }
            }
            bool SyncGeneratedOffers()
            {
                var choice=p.Choice;
                if(choice.ChoiceAction!=ChoiceAction.STACK || r.offers.Length==0 ||
                   r.offers.Length!=choice.Choices.Count ||
                   !game.IdEntityDic.TryGetValue(choice.SourceId,out var source) ||
                   r.offers.Select(x=>x.id).Distinct().Count()!=r.offers.Length)
                    return false;
                bool gifted=DarkGifts.IsGiftChoice(choice);
                if(gifted)
                {
                    if(r.gifts==null || !r.offers.All(x=>r.gifts.TryGetValue(x.id,out var spell) &&
                       DarkGifts.Registry.Any(g=>g.SpellId==spell) && ResolveCard(x.card).Type==CardType.MINION))
                        return false;
                }
                else if(source.Card.Id is not ("CAP_405" or "CAP_105") ||
                    (!string.IsNullOrEmpty(r.choiceSource) && r.choiceSource!="0" &&
                     ids.GetValueOrDefault(choice.SourceId)!=r.choiceSource)) return false;
                var old=choice.Choices.Select(id=>game.IdEntityDic[id]).ToList();
                if(old.Any(c=>c.Zone!=p.SetasideZone || ids.ContainsKey(c.Id))) return false;
                if(!gifted && old.Select(c=>c.Card.Id).Order().SequenceEqual(r.offers.Select(x=>x.card).Order())) return false;
                if(source.Card.Id=="CAP_405" && !old.All(c=>Component(c.Card.Id))) return false;
                if(source.Card.Id=="CAP_405" && !r.offers.All(x=>Component(x.card))) return false;
                static bool Component(string id)=>id.Length==9 && id.StartsWith("CAP_405t") && id[^1] is >= '1' and <= '9';
                var live=new List<int>();
                foreach(var x in r.offers)
                {
                    var item=old.FirstOrDefault(c=>c.Card.Id==x.card);
                    if(item==null)
                    {
                        item=Entity.FromCard(p,ResolveCard(x.card),zone:p.SetasideZone);
                        item[Generic.PrivateDecisionOfferTag]=p.PlayerId;
                        item[GameTag.CREATOR]=gifted?source[GameTag.CREATOR]:choice.SourceId;
                        item[GameTag.DISPLAYED_CREATOR]=item[GameTag.CREATOR];
                    }
                    else old.Remove(item);
                    if(gifted)
                    {
                        var spell=Entity.FromCard(p,ResolveCard(r.gifts[x.id]),
                            new EntityData{[GameTag.CREATOR]=choice.SourceId},p.SetasideZone);
                        DarkGifts.SetTag(item,GameTag.DARK_GIFT_ENTITY,spell.Id);
                    }
                    live.Add(item.Id);
                }
                foreach(var item in old) item[Generic.PrivateDecisionOfferTag]=0;
                choice.Choices=live;
                mirror.Corrections++;
                return true;
            }
            bool RestoreAbilityChoice()
            {
                // Recreate the pending effect in the simulator only. Never replay a client click.
                var body = p.BoardZone.OfType<Minion>().SingleOrDefault(m=>ids.GetValueOrDefault(m.Id)==r.choiceSource);
                if(body==null || !OldGodRules.HasAbilities(body)) return false;
                var catalog = OldGodRules.Catalog(body.Card.Id);
                string Canon(string card)=>body.Card.Id=="BE_013" && card=="BE_013t3" ? "BE_013t6" : card;
                if(!r.offers.All(o=>catalog.Contains(Canon(o.card)))) return false;
                var offered=r.offers.ToDictionary(o=>Canon(o.card),o=>o.id);
                var activate=Legal(game,0).OfType<ActivateOldGodTask>().SingleOrDefault(t=>t.Source==body);
                if(activate==null) throw new Exception("old_god_activation_not_legal");
                Apply(game,activate);
                if(p.Choice==null || p.Choice.Choices.Count!=offered.Count)
                    throw new Exception("old_god_choice_mismatch");
                foreach(var i in p.Choice.Choices)
                {
                    if(!offered.Remove(Canon(game.IdEntityDic[i].Card.Id),out var clientId))
                        throw new Exception("old_god_choice_identity_mismatch");
                    ids.Add(i,clientId);
                }
                choiceMode="old_god";
                return true;
            }
            var legal=Legal(game,session.Step).Where(t=>t.Controller==p && t.PlayerTaskType!=PlayerTaskType.CONCEDE).ToList();
            Move[] unmatched = [];
            Move Describe(PlayerTask t)
            {
                var v=AutoExternalSeat.ActionView(t);
                string Id(string key)=>v.GetValueOrDefault(key) is int i ? ids.GetValueOrDefault(i,"?") : "";
                return new Move((string)v["kind"],Id("source"),Id("target"),v.GetValueOrDefault("choose") as string ?? "");
            }
            if(!r.mulligan && r.offers.Length==0)
            {
                // Root-only corrections. Keep the engine's source, branch,
                // payment eligibility and placement; never infer a client target.
                foreach(var move in r.allowed.Except(legal.Select(Describe)).ToArray())
                {
                    if(move.kind!="play") continue;
                    var templates=legal.OfType<PlayCardTask>().Where(t=>
                        t.Source is Minion && t.Source.Zone==p.HandZone && t.ActionTarget!=null &&
                        (Describe(t) with {target=move.target}) == move)
                        .DistinctBy(t=>t.ZonePosition).ToArray();
                    if(templates.Length==0) continue;
                    var source=templates[0].Source;
                    Minion target=null;
                    if(source.Card.Id=="JAIL_101" && move.target=="" && move.choose=="")
                    {
                        if(r.allowed.Any(m=>m.source==move.source && m.kind=="play" && m.target!="") ||
                           q.BoardZone.OfType<Minion>().Any(m=>BonusEffects.Pool.Any(k=>BonusEffects.Active(m,k)))) continue;
                    }
                    else if((source.Card.Id,move.choose) is ("NEW1_008","NEW1_008b")
                        or ("EX1_166","EX1_166a") or ("EX1_166","EX1_166b"))
                    {
                        target=p.BoardZone.Concat(q.BoardZone).OfType<Minion>()
                            .SingleOrDefault(m=>ids.GetValueOrDefault(m.Id)==move.target);
                        if(target==null || !target.CantBeTargetedBySpells || target.Untouchable ||
                           target.IsDormant || target.IsImmune || (target.Controller==q && target.HasStealth)) continue;
                    }
                    else continue;
                    foreach(var template in templates)
                        legal.Add(PlayCardTask.Any(p,source,target,template.ZonePosition,template.ChooseOne,true));
                }
                unmatched=r.allowed.Except(legal.Select(Describe)).ToArray();
                legal.RemoveAll(t=>!r.allowed.Contains(Describe(t)));
                if(legal.All(t=>t.PlayerTaskType==PlayerTaskType.END_TURN) && r.allowed.Any(x=>x.kind!="end"))
                {
                    if(continuing) return Recover("action_mismatch");
                    throw new Exception("unmatched_legal_actions");
                }
            }
            if(legal.Count==0 && continuing) return Recover("legal_changed");
            if(legal.Count==0) throw new Exception("no_matching_actions");
            var verified=new List<string>();
            if(r.verifyBranches)
            {
                foreach(var task in legal.DistinctBy(Describe))
                {
                    var move=Describe(task);
                    if(!(move.kind=="prepare" || (move.kind=="play" &&
                        (task.Source.Card.Id is "JAIL_101" or "ULD_292" or "DMF_061" or "TTN_955" or "RLK_654" or "DEEP_027" or "GDB_851" || task.ActionTarget is Minion {CantBeTargetedBySpells:true})))) continue;
                    var copy=game.CloneExact();
                    var actor=copy.CurrentPlayer;
                    var card=copy.IdEntityDic[task.Source.Id];
                    var victim=task.ActionTarget==null ? null : copy.IdEntityDic[task.ActionTarget.Id];
                    var manaBefore=actor.RemainingMana;
                    var priorDamage=victim is Minion m ? m.Damage : 0;
                    var countBefore=actor.BoardZone.Count;
                    var beforeHand=actor.HandZone.Count;
                    var beforeArmor=actor.Hero.Armor;
                    var crystals=actor.BaseMana;
                    var wounds=actor.Opponent.BoardZone.OfType<Minion>().Sum(t=>t.Damage);
                    var spellCosts=actor.HandZone.OfType<Spell>().Where(t=>t.Id!=card.Id && t.Cost>0)
                        .ToDictionary(t=>t.Id,t=>t.Cost);
                    var statsBefore=card is Minion unit ? (unit.AttackDamage,unit.BaseHealth) : (0,0);
                    PlayerTask test=task is PlayCardTask play ? PlayCardTask.Any(actor,card,victim,play.ZonePosition,play.ChooseOne,true)
                        : PrepareCardTask.Any(actor,card);
                    Apply(copy,test);
                    if(victim is Minion check && ((move.choose=="EX1_166a" && check.Damage!=priorDamage+2) ||
                       (move.choose=="EX1_166b" && !check.IsSilenced) ||
                       (move.choose=="NEW1_008b" && check.Damage!=Math.Max(0,priorDamage-7))))
                        throw new Exception("branch_target_effect_missing "+move.choose);
                    if(card is Minion body && ((move.choose=="ULD_292a" &&
                        (body.AttackDamage!=statsBefore.Item1+2 || body.BaseHealth!=statsBefore.Item2+2)) ||
                        (move.choose=="ULD_292b" && countBefore<6 && (actor.BoardZone.Count!=countBefore+2 ||
                            !actor.BoardZone.OfType<Minion>().Any(x=>x.Id!=body.Id && x.Card.Id==body.Card.Id &&
                                x.AttackDamage==body.AttackDamage && x.BaseHealth==body.BaseHealth)))))
                        throw new Exception($"surger_effect_missing {move.choose} {statsBefore} -> {body.AttackDamage}/{body.BaseHealth} {countBefore}->{actor.BoardZone.Count}");
                    if(move.choose is "DMF_061a" or "DMF_061b" or "TTN_955A" or "TTN_955B" or "RLK_654a" or "RLK_654b" or "DEEP_027a" or "DEEP_027b" or "GDB_851a" or "GDB_851b")
                    {
                        bool applied=move.choose switch {
                            "DEEP_027a"=>actor.HandZone.Count==beforeHand-3,
                            "DEEP_027b"=>actor.BaseMana==crystals-1,
                            "GDB_851a"=>actor.Opponent.BoardZone.OfType<Minion>().Sum(t=>t.Damage)==wounds+4,
                            "GDB_851b"=>victim is Minion asleep && asleep.IsDormant && DormantRules.TurnsRemaining(asleep)==2,
                            "DMF_061a"=>actor.HandZone.Count==beforeHand,
                            "DMF_061b"=>actor.BoardZone.Count==countBefore+2 &&
                                actor.BoardZone.Any(t=>t.Card.Id=="DMF_061t2"),
                            "TTN_955A"=>actor.HandZone.Count==beforeHand+1,
                            "TTN_955B"=>spellCosts.Count>0 && spellCosts.All(t=>copy.IdEntityDic[t.Key].Cost==t.Value-1),
                            "RLK_654a"=>actor.Hero.Armor==beforeArmor+12,
                            "RLK_654b"=>actor.BoardZone.Count==countBefore+2 &&
                                actor.BoardZone.Count(t=>t.Card.Id=="RLK_654t" && t[GameTag.TAUNT]>0)==2,
                            _=>false
                        };
                        if(!applied) throw new Exception("historical_effect_missing "+move.choose);
                    }
                    else if(move.kind=="prepare" ? card[GameTag.PREPARED]==0 || actor.RemainingMana>=manaBefore :
                        !actor.BoardZone.Any(c=>c.Id==card.Id)) throw new Exception("branch_not_applied");
                    verified.Add($"{card.Card.Id}:{move.kind}:{move.choose}:{move.target}:{manaBefore}->{actor.RemainingMana}");
                }
            }
            trace.BeforeDecision(game);
            long before=ReplyPairedDraws;
            int hits=ai.PlanReuseHits, misses=ai.PlanReuseMisses;
            var importMs=timer.Elapsed.TotalMilliseconds;
            long rpcStart=AutoStoneProfile.RpcTicks, callsStart=AutoStoneProfile.Rpcs;
            var best=ai.ChooseWithEndCheck(game,legal,out var initialEndVia);
            var winRate=r.includeRate && !r.mulligan && r.offers.Length==0 && unmatched.Length==0 && mirror.Gaps.Count==0
                ? ai.EstimatePercent(game,p,model,trace,false) : null;
            var rpcMs=(AutoStoneProfile.RpcTicks-rpcStart)*1000.0/System.Diagnostics.Stopwatch.Frequency;
            var rpcCalls=AutoStoneProfile.Rpcs-callsStart;
            var searchMs=timer.Elapsed.TotalMilliseconds-importMs;
            var diagnostics=new {winRate,heroAttack=p.Hero.AttackDamage,playedQuest=QuestRules.HasPlayedQuest(p),chefProgress=p.SecretZone.ModernQuests.FirstOrDefault(c=>c.Card.Id=="TLC_EVENT_400")?.QuestProgress,initialEndVia,endRechecked=initialEndVia!=null,importMs,searchMs,rpcMs,rpcCalls,profile,choiceMode,unmatched,verified,legalCount=legal.Count,handIds=p.HandZone.Select(c=>ids.GetValueOrDefault(c.Id)).ToArray(),
                resolvedPicks,tokenBindings,hiddenSamples,deckEvidence=r.enemyOriginals?.Length??0,herald=HeraldRules.Count(p),planReuse=search.PlanReuse,recovery=continuing?null:mirror.Recovery,mayContinue=continuing,sessionId=mirror.Serial,step=session.Step,advanced,corrections=mirror.Corrections,skipped=mirror.Skipped,gaps=mirror.Gaps.ToArray(),reused=ai.PlanReuseHits>hits,rejected=ai.PlanReuseMisses>misses};
            session.Legal=legal;
            mirror.Pending=best;
            if(best is ChooseTask pick)
            {
                var selected=pick.Choices.Select(i=>ids[i]).ToArray();
                return Save(new {kind=r.mulligan?"keep":"choice",selected,diagnostics});
            }
            var action=Describe(best);
            return Save(new {diagnostics,action.kind,action.source,action.target,action.choose,slot=best is PlayCardTask t?t.ZonePosition:-1,via=ai.LastDecision?.Kind,replyDraws=ReplyPairedDraws-before});
            void ReconcileHand()
            {
                // A transient removal for sorting must not deliver Godfrey's
                // retained draw into the slot we are about to reinsert into.
                using var mutation=p.HandZone.BeginCardStateMutation();
                var desired=r.hand.ToDictionary(x=>x.id);
                // Reserve exact bindings first. A simulated draw can fill only one
                // remaining slot, even when several copies share the same card id.
                var retained=new HashSet<int>();
                foreach(var item in p.HandZone)
                {
                    if(ids.TryGetValue(item.Id,out string bound) && desired.TryGetValue(bound,out var live)
                        && live.card==item.Card.Id)
                    {
                        retained.Add(item.Id);
                        desired.Remove(bound);
                    }
                }
                foreach(var item in p.HandZone.ToArray())
                {
                    if(retained.Contains(item.Id)) continue;
                    if(!ids.ContainsKey(item.Id))
                    {
                        var slot=desired.Values.FirstOrDefault(x=>x.card==item.Card.Id);
                        if(slot!=null)
                        {
                            ids[item.Id]=slot.id;
                            desired.Remove(slot.id);
                            continue;
                        }
                    }
                    p.HandZone.Remove(item);
                    if(!ids.ContainsKey(item.Id) && item.Card.Id!="GAME_005") p.DeckZone.Add(item);
                    else p.SetasideZone.Add(item);
                    mirror.Corrections++;
                }
                for(int i=0;i<r.hand.Length;i++)
                {
                    var x=r.hand[i];
                    var card=p.HandZone.FirstOrDefault(c=>ids.GetValueOrDefault(c.Id)==x.id && c.Card.Id==x.card)
                        ?? p.HandZone.FirstOrDefault(c=>!ids.ContainsKey(c.Id) && c.Card.Id==x.card);
                    if(card==null)
                    {
                        var drawn=p.DeckZone.FirstOrDefault(c=>c.Card.Id==x.card);
                        if(drawn!=null) card=p.DeckZone.Remove(drawn);
                        else card=Entity.FromCard(p,ResolveCard(x.card));
                        p.HandZone.Add(card,i);
                        mirror.Corrections++;
                    }
                    else if(card.ZonePosition!=i) p.HandZone.Add(p.HandZone.Remove(card),i);
                    ids[card.Id]=x.id;
                    SyncTags(card,x);
                    SyncHand(card,x);
                }
            }
            void SyncHand(IPlayable card, Piece x)
            {
                if(card.Cost!=x.cost) game.SyncLiveHandCost(card,x.cost);
                // Missing log tags default to zero. Require positive health
                // before applying the observed hand buff to a minion.
                if(card is Minion && x.maxHp>0)
                {
                    card[GameTag.ATK]=x.attack;
                    card[GameTag.HEALTH]=x.maxHp;
                }
            }
            void SyncTags(IPlayable entity, Piece piece)
            {
                if(piece.tags==null) return;
                foreach(var tag in new[]{GameTag.WINDFURY,GameTag.RUSH,GameTag.CHARGE,GameTag.POISONOUS,
                    GameTag.LIFESTEAL,GameTag.DORMANT,GameTag.IMMUNE,GameTag.CANT_ATTACK,GameTag.UNTOUCHABLE,
                    GameTag.CANT_BE_TARGETED_BY_SPELLS,GameTag.CANT_BE_TARGETED_BY_HERO_POWERS,
                    GameTag.LOCATION_ACTION_COOLDOWN,GameTag.PREPARED,GameTag.PREPARING})
                    if(piece.tags.TryGetValue(tag.ToString(),out int n)) entity[tag]=n;
            }
            void Restore(Controller player,Side side)
            {
                var h=player.Hero;
                ids[h.Id]=side.hero.id;
                SyncTags(h,side.hero);
                h[GameTag.NUM_ATTACKS_THIS_TURN]=side.hero.attacks;
                h[GameTag.HEALTH]=side.hero.maxHp;
                h[GameTag.DAMAGE]=side.hero.damage;
                h[GameTag.ARMOR]=side.hero.armor;
                h[GameTag.FROZEN]=side.hero.frozen;
                h[GameTag.EXHAUSTED]=side.hero.exhausted?1:0;
                if(side.weapon is Piece w)
                {
                    var weapon=h.Weapon;
                    if(weapon==null || weapon.Card.Id!=w.card || (ids.TryGetValue(weapon.Id,out var wid) && wid!=w.id))
                    {
                        h.Weapon=null;
                        weapon=(Weapon)Entity.FromCard(player,ResolveCard(w.card));
                        h.AddWeapon(weapon);
                    }
                    ids[weapon.Id]=w.id;
                    SyncTags(weapon,w);
                    weapon[GameTag.ATK]=w.attack;
                    weapon[GameTag.DURABILITY]=w.maxHp;
                    weapon[GameTag.DAMAGE]=w.damage;
                }
                else if(h.Weapon!=null) h.Weapon=null;
                if(side.power is Piece power)
                {
                    // Priest portrait variant of Lesser Heal. Preserve the client entity id.
                    var powerId=power.card=="CS1h_001_H1" ? "CS1h_001" : power.card;
                    if(h.HeroPower.Card.Id!=powerId && TryCard(powerId) is Card actual && actual.Type==CardType.HERO_POWER && actual.Implemented)
                        h.HeroPower=(HeroPower)Entity.FromCard(player,actual);
                    ids[h.HeroPower.Id]=power.id;
                    h.HeroPower[GameTag.EXHAUSTED]=power.exhausted?1:0;
                    h.HeroPower[GameTag.COST]=power.cost;
                }
                var zone=player.BoardZone;
                bool changedBoard=false;
                void Retire(IPlayable obj)
                {
                    if(obj is Minion m) player.SetasideZone.Add(zone.Remove(m));
                    else player.SetasideZone.Add(zone.Remove((BoardObject)obj));
                }
                foreach(var item in zone.Slots.ToArray())
                {
                    int index=item.ZonePosition;
                    if(index>=0 && index<side.board.Length && side.board[index].card==item.Card.Id &&
                        (!ids.TryGetValue(item.Id,out var cid) || cid==side.board[index].id)) continue;
                    if(ids.TryGetValue(item.Id,out var mapped) && side.board.Any(x=>x.id==mapped && x.card==item.Card.Id)) continue;
                    changedBoard=true;
                    Retire(item);
                    mirror.Corrections++;
                }
                for(int i=0;i<side.board.Length;i++)
                {
                    var x=side.board[i];
                    var c=zone.Slots.FirstOrDefault(o=>ids.GetValueOrDefault(o.Id)==x.id && o.Card.Id==x.card)
                        ?? zone.Slots.FirstOrDefault(o=>!ids.ContainsKey(o.Id) && o.Card.Id==x.card);
                    if(c==null || c.ZonePosition!=i)
                    {
                        changedBoard=true;
                        if(c==null) c=Entity.FromCard(player,ResolveCard(x.card));
                        else if(c is Minion moved) zone.Remove(moved);
                        else zone.Remove((BoardObject)c);
                        if(c is Minion added) zone.Add(added,i);
                        else zone.Add((BoardObject)c,i);
                        if(continuing) mirror.Corrections++;
                    }
                    ids[c.Id]=x.id;
                    SyncTags(c,x);
                    c[GameTag.EXHAUSTED]=x.exhausted?1:0;
                    if(c.Card.Type==CardType.LOCATION)
                    {
                        c[GameTag.DURABILITY]=x.maxHp;
                        c[GameTag.DAMAGE]=x.damage;
                    }
                    if(c is Minion minion)
                    {
                        c[GameTag.HEALTH]=x.maxHp;
                        c[GameTag.DAMAGE]=x.damage;
                        c[GameTag.FROZEN]=x.frozen;
                        c[GameTag.TAUNT]=x.taunt;
                        c[GameTag.DIVINE_SHIELD]=x.shield;
                        c[GameTag.STEALTH]=x.stealth;
                        if(x.used is {Length:4})
                            game.SyncLiveOldGodState(minion,OldGodRules.Catalog(x.card).Where((_,i)=>x.used[i]>0).ToArray(),0);
                        game.SyncLiveMinionReadiness(minion,x.exhausted,x.turns,x.attacks);
                    }
                }
                // Reordered, added and removed aura sources take effect lazily.
                // Settle them before deriving base ATK, without advancing a turn.
                if(changedBoard && game.Auras.Count>0) game.AuraUpdate();
                foreach(var body in zone.Slots)
                    if(body is Minion minion && ids.TryGetValue(body.Id,out var liveId) &&
                        side.board.FirstOrDefault(x=>x.id==liveId) is Piece live)
                        body[GameTag.ATK]=Math.Max(0,live.attack-(minion.AuraEffects?.ATK??0));
                // Client ATK is the displayed total. Character.AttackDamage adds
                // the live aura again on read, and Hero adds its active weapon.
                int weaponAttack=game.CurrentPlayer==player ? h.Weapon?.AttackDamage??0 : 0;
                h[GameTag.ATK]=Math.Max(0,side.hero.attack-weaponAttack-(h.AuraEffects?.ATK??0));
                int Count(string tag) => side.progress?.GetValueOrDefault(tag) ?? 0;
                var dead=side.dead.ToList();
                if(continuing)
                    foreach(var minion in player.GraveyardZone.OfType<Minion>()) dead.Remove(minion.Card.Id);
                game.SyncLiveGlobalProgress(player, Count("HERALD_COLOSSAL_AMOUNT"),
                    Count("HERALD_COLOSSAL_CLASS"), Count("IMBUE"), Count("CORPSES_SPENT_THIS_GAME"),
                    0, continuing ? 0 : Count("NUM_SPELLS_PLAYED_THIS_GAME"), null, 0, dead);
            }
        }
    }
}
