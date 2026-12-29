// Codex Clash Panel · 只有总开关和分组开关同时开启时，网站才加入直连规则。
var LOCAL_FLAGS = @@FLAGS@@;
var BASE_RULES = @@RULES@@;
var DIRECT_SETS = @@SETS@@;
function enabledSites(sets) {
    var result = [], seen = Object.create(null);
    sets.forEach(function(group) {
        if (!group.enabled) return;
        group.entries.forEach(function(value) {
            if (!seen[value]) {
                result.push(value);
                seen[value] = true;
            }
        });
    });
    return result;
}
var DIRECT_LIST = enabledSites(DIRECT_SETS);
var AI_ROUTE = "GPT 与 Skydive 出口";
var AUTO_ROUTE = "自动 · 订阅代理";
var PASS_ROUTE = "自动 · 跟随订阅";
function list(value) {return Array.isArray(value) ? value : [];}
function has(arr,x){return arr.indexOf(x)>=0;}
function safeName(n) {
    return typeof n==="string" && n.trim() && !/[,()\r\n]/.test(n) &&
        !/^(global|direct|reject.*|pass.*|compatible|dns|block|drop|bypass)$/i.test(n.trim()) &&
        !/(直连|直連|拒绝|拒絕|拦截|攔截|广告|廣告|去广|去廣|屏蔽|回国|回國|国内专用|中国大陆|剩余流量|距离下次|到期时间|流量重置|blocklist|direct|reject|bypass|adblock)/i.test(n);
}
function candidate(config,groups,rules) {
    var nodes=Object.create(null), byName=Object.create(null), memo=Object.create(null);
    var providers=config["proxy-providers"]||{};
    list(config.proxies).forEach(function(p){
        if(p && safeName(p.name) && !/^(direct|reject|reject-drop|pass|dns|compatible)$/i.test(p.type||""))nodes[p.name]=true;
    });
    groups.forEach(function(g){if(g && g.name)byName[g.name]=g;});
    function reachable(n,seen){
        if(!safeName(n)||has(seen,n)||seen.length>32)return false;
        if(nodes[n])return true;
        if(memo[n])return true;
        var g=byName[n];
        if(!g||!(/^(select|url-test|fallback|load-balance|relay)$/i.test(g.type||"")))return false;
        var ok=((g["include-all"]||g["include-all-proxies"])&&Object.keys(nodes).length>0)||
               ((g["include-all"]||g["include-all-providers"])&&Object.keys(providers).length>0)||
               list(g.use).some(function(u){return Object.prototype.hasOwnProperty.call(providers,u);})||
               list(g.proxies).some(function(p){return reachable(p,seen.concat([n]));});
        if(ok)memo[n]=true;
        return ok;
    }
    var names=groups.map(function(g){return g.name;}).filter(function(n){return reachable(n,[]);});
    var late="",hint="",ai="",i,r,parts,target;
    for(i=0;i<rules.length;i++){
        if(typeof rules[i]!=="string")continue;
        r=rules[i];parts=r.split(",");
        if(/^\s*(MATCH|FINAL)\s*$/i.test(parts[0])&&parts[1]){
            target=parts[1].trim();
            if(reachable(target,[]))late=target;
            break;
        }
        if(parts.length>=3){
            target=parts[2].trim();
            if(!ai && /^(domain-suffix|domain|geosite|rule-set)$/i.test(parts[0]) &&
               /^(openai|chatgpt|chatgpt\.com|openai\.com|openai-chatgpt)$/i.test(parts[1]) && reachable(target,[]))ai=target;
            if(!hint && /^(geosite|rule-set)$/i.test(parts[0]) && /^(geolocation-!cn|gfw|proxy)$/i.test(parts[1])&&reachable(target,[]))hint=target;
        }
    }
    function find(re) {for(var j=0;j<names.length;j++)if(re.test(names[j]))return names[j];return "";}
    var choice=ai||find(/open[\s_-]?ai|chat[\s_-]?gpt/i)||late||hint||
        find(/国外默认|國外默認|节点选择|節點選擇|代理选择|代理選擇|代理节点|境外代理|国外代理|国际出口|国外流量|海外流量|手动选择|手動選擇|(^|[^a-z])(proxy|proxies|select|outbound|global proxy)([^a-z]|$)/i)||
        find(/自动选择|自動選擇|故障转移|自動測速|自动测速|url-test|auto.select|fallback/i);
    if(!choice && names.length===1 && !/视频|流媒|媒体|游戏|下载|电视|影音|港台|netflix|telegram|disney|steam|game|media/i.test(names[0])){
        var single=byName[names[0]];
        if(!list(single.proxies).some(function(x){return /^(DIRECT|REJECT.*|PASS.*|GLOBAL)$/i.test(x);}))choice=names[0];
    }
    if(!choice && !groups.length && Object.keys(nodes).length===1)choice=Object.keys(nodes)[0];
    return {name:choice,options:names.length?names:Object.keys(nodes),providers:!names.length?Object.keys(providers):[]};
}
function plan(config,flags) {
    var rules=list(config.rules),groups=list(config["proxy-groups"]),extra=[],added=[];
    var occupied=groups.concat(list(config.proxies)).map(function(x){return x.name;}).concat(Object.keys(config["proxy-providers"]||{}));
    var pick=candidate(config,groups,rules);
    var conflict=[AI_ROUTE,AUTO_ROUTE,PASS_ROUTE].some(function(n){return has(occupied,n);});
    var directConflict=has(occupied,"自定义直连");
    if((flags.sky||flags.gpt)&&!conflict&&(pick.name||pick.options.length||pick.providers.length)){
        var auto=pick.name?AUTO_ROUTE:PASS_ROUTE;
        var route={name:AI_ROUTE,type:"select",proxies:[auto].concat(pick.options)};
        if(pick.providers.length)route.use=pick.providers;
        added.push(route);
        added.push({name:auto,type:"select",hidden:true,proxies:[pick.name||"PASS"]});
        if(flags.sky)extra.push(BASE_RULES[0].split(",").slice(0,-1).join(",")+","+AI_ROUTE);
        if(flags.gpt)for(var i=1;i<5;i++){
            var rule=BASE_RULES[i];extra.push(rule.slice(0,rule.lastIndexOf(",")+1)+AI_ROUTE);
        }
    }
    if(flags.sites&&DIRECT_LIST.length&&!directConflict){
        DIRECT_LIST.forEach(function(v){
            extra.push(v+",自定义直连"+(v.indexOf("IP-CIDR,")===0?",no-resolve":""));
        });
        added.push({name:"自定义直连",type:"select",proxies:["DIRECT"]});
    }
    // 保留原订阅的分组，只有控制台本次生成的组在代理页隐藏。
    added=added.map(function(g){
        var h={};
        Object.keys(g).forEach(function(k){h[k]=g[k];});
        h.hidden=true;
        return h;
    });
    return {extra:extra,added:added,baseRules:rules,baseGroups:groups,chosen:pick.name,conflict:conflict,directConflict:directConflict};
}
function main(config,profileName){
    var p=plan(config,LOCAL_FLAGS);
    if(p.extra.length)config.rules=p.extra.concat(p.baseRules);
    if(p.added.length)config["proxy-groups"]=p.baseGroups.concat(p.added);
    return config;
}
