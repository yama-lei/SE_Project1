import React, { createContext, useContext, useState } from "react";
import {
  Pressable,
  ScrollView,
  Text,
  TextInput,
  View,
  StyleSheet,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { router, type Href } from "expo-router";

const green = "#07bf65",
  gray = "#999",
  bg = "#ededed";
const colors = [
  "#f59836",
  "#23a3ed",
  "#f15e66",
  "#8463ed",
  "#d9a12d",
  "#e879a4",
  "#428bd3",
  "#52a783",
  "#ec7870",
  "#999",
];
const categories = [
  "餐饮",
  "交通",
  "购物",
  "居住",
  "娱乐",
  "医疗",
  "教育",
  "通讯",
  "人情",
  "其他",
];
type Entry = {
  name: string;
  amount: number;
  icon: string;
  who: string;
  date: string;
  time: string;
  status: string;
};
const initial: Entry[] = [
  ["晚餐", -128, "餐", "我", "10月31日", "18:42", "已入账"],
  ["地铁通勤", -6, "交", "小林", "10月31日", "08:15", "草稿"],
  ["超市日用品", -256.4, "购", "小王", "10月30日", "20:03", "已入账"],
  ["电费", -46, "住", "我", "10月29日", "09:30", "已撤回"],
  ["打车", -42, "交", "小林", "10月29日", "22:10", "已作废"],
  ["十月工资", 7560, "薪", "我", "10月25日", "10:00", "已入账"],
].map(([name, amount, icon, who, date, time, status]) => ({
  name: String(name),
  amount: Number(amount),
  icon: String(icon),
  who: String(who),
  date: String(date),
  time: String(time),
  status: String(status),
}));
function useLedger() {
  const [entries, setEntries] = useState(initial),
    [budget, setBudget] = useState(6000),
    [read, setRead] = useState(false),
    [settled, setSettled] = useState(false),
    [user, setUser] = useState("小明"),
    [resisted, setResisted] = useState(3);
  return {
    entries,
    setEntries,
    budget,
    setBudget,
    read,
    setRead,
    settled,
    setSettled,
    user,
    setUser,
    resisted,
    setResisted,
  };
}
const Context = createContext<ReturnType<typeof useLedger> | null>(null);
export function LedgerProvider({ children }: React.PropsWithChildren) {
  return <Context.Provider value={useLedger()}>{children}</Context.Provider>;
}
const money = (n: number) =>
  n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
function go(page: string) {
  router.navigate((page === "home" ? "/" : "/" + page) as Href);
}
function Label({
  children,
  size = 15,
  color = "#171717",
  bold = false,
}: React.PropsWithChildren<{ size?: number; color?: string; bold?: boolean }>) {
  return (
    <Text style={{ fontSize: size, color, fontWeight: bold ? "700" : "400" }}>
      {children}
    </Text>
  );
}
function Tap({
  children,
  onPress,
  style,
}: React.PropsWithChildren<{
  onPress?: () => void;
  style?: import("react-native").StyleProp<import("react-native").ViewStyle>;
}>) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={style}>
      {children}
    </Pressable>
  );
}
function Badge({
  icon,
  color = green,
  square = false,
}: {
  icon: string;
  color?: string;
  square?: boolean;
}) {
  return (
    <View
      style={[
        s.badge,
        {
          backgroundColor: square ? color : color + "20",
          borderRadius: square ? 6 : 22,
        },
      ]}
    >
      <Label bold color={square ? "white" : color}>
        {icon}
      </Label>
    </View>
  );
}
function Row({
  title,
  detail,
  end,
  icon,
  color,
  onPress,
  square = false,
}: {
  title: string;
  detail?: string;
  end?: string;
  icon?: string;
  color?: string;
  onPress?: () => void;
  square?: boolean;
}) {
  return (
    <Pressable disabled={!onPress} onPress={onPress} style={s.row}>
      {icon && <Badge {...{ icon, color, square }} />}
      <View style={{ flex: 1, gap: 3 }}>
        <Label>{title}</Label>
        {detail && (
          <Label size={12} color={gray}>
            {detail}
          </Label>
        )}
      </View>
      <Label color={onPress ? green : "#555"}>{end}</Label>
    </Pressable>
  );
}
function Band({ children }: React.PropsWithChildren) {
  return (
    <View style={s.band}>
      <Label size={12} color="#737373">
        {children}
      </Label>
    </View>
  );
}
function Button({ title, action }: { title: string; action: () => void }) {
  return (
    <Tap style={s.button} onPress={action}>
      <Label bold color="white">
        {title}
      </Label>
    </Tap>
  );
}
function Meter({ ratio }: { ratio: number }) {
  return (
    <View style={s.track}>
      <View
        style={{
          height: 5,
          width: (Math.min(1, ratio) * 100 + "%") as `${number}%`,
          backgroundColor: ratio >= 0.8 ? "#ff9f31" : green,
        }}
      />
    </View>
  );
}
const tabs = [
  ["home", "▦", "概览"],
  ["records", "☰", "记录"],
  ["settle", "Ⓨ", "结算"],
  ["me", "●", "我的"],
];
const titles: Record<string, string> = {
  home: "家庭账本",
  records: "账单",
  add: "记一笔",
  settle: "结算",
  me: "",
  members: "成员管理",
  login: "",
  import: "截图导入",
  budget: "预算与储蓄目标",
  notify: "站内通知",
  log: "操作日志",
};
export function LedgerScreen({ page }: { page: string }) {
  const l = useContext(Context)!;
  const [filter, setFilter] = useState("全部"),
    [panel, setPanel] = useState(""),
    [amount, setAmount] = useState("128.00"),
    [editingAmount, setEditingAmount] = useState(false),
    [note, setNote] = useState("晚餐"),
    [cat, setCat] = useState("餐饮"),
    [income, setIncome] = useState(false),
    [register, setRegister] = useState(false),
    [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [draft, setDraft] = useState(""),
    [error, setError] = useState(""),
    [imported, setImported] = useState(false),
    [serial, setSerial] = useState(""),
    [time, setTime] = useState("今天 18:42");
  const active = ["add", "import"].includes(page)
    ? "records"
    : ["members", "budget", "notify", "log"].includes(page)
      ? "me"
      : page;
  const fresh = l.entries
    .slice(0, l.entries.length - initial.length)
    .filter((e) => e.status === "已入账");
  const expense = 4280 - fresh.reduce((a, e) => a + Math.min(0, e.amount), 0),
    totalIncome = 7560 + fresh.reduce((a, e) => a + Math.max(0, e.amount), 0);
  const back = () => (router.canGoBack() ? router.back() : go("home"));
  const toggle = (p: string) => setPanel(panel === p ? "" : p);
  function save(status: string) {
    if (!Number.isFinite(Number(amount)) || Number(amount) <= 0) {
      setError("请输入有效金额");
      return;
    }
    const now = new Date();
    l.setEntries((old) => [
      {
        name: note.trim() || cat,
        amount: Number(amount) * (income ? 1 : -1),
        icon: cat[0],
        who: "我",
        date: now.getMonth() + 1 + "月" + now.getDate() + "日",
        time: time.replace("今天 ", ""),
        status,
      },
      ...old,
    ]);
    go("records");
  }
  function entry(e: Entry, i: number) {
    return (
      <Row
        key={i}
        title={e.name}
        icon={e.icon}
        color={
          e.icon === "薪"
            ? green
            : colors[
                Math.max(
                  0,
                  categories.findIndex((c) => c[0] === e.icon),
                )
              ]
        }
        detail={
          e.who +
          " · " +
          e.time +
          (e.status === "已入账" ? "" : " · " + e.status)
        }
        end={(e.amount > 0 ? "+" : "-") + money(Math.abs(e.amount))}
      />
    );
  }
  const chips = (
    items: string[],
    value: string,
    select: (x: string) => void,
  ) => (
    <View style={s.chips}>
      {items.map((x) => (
        <Tap key={x} onPress={() => select(x)}>
          <Label color={value === x ? green : "#666"} bold={value === x}>
            {x}
          </Label>
        </Tap>
      ))}
    </View>
  );
  const input = (
    value: string,
    change: (v: string) => void,
    placeholder: string,
    secret = false,
  ) => (
    <TextInput
      accessibilityLabel={placeholder}
      style={s.input}
      value={value}
      onChangeText={change}
      placeholder={placeholder}
      secureTextEntry={secret}
    />
  );
  const headerAction: Record<string, [string, () => void]> = {
    home: ["＋", () => go("add")],
    records: ["筛选", () => toggle("filter")],
    add: ["存草稿", () => save("草稿")],
    settle: ["历史", () => toggle("history")],
    members: ["邀请", () => toggle("invite")],
    import: ["历史", () => toggle("history")],
    notify: ["全部已读", () => l.setRead(true)],
    log: ["筛选", () => toggle("filter")],
  };
  let content: React.ReactNode, footer: React.ReactNode;
  if (page === "home") {
    content = (
      <>
        <View style={s.hero}>
          <Label color="white" size={12}>
            本月结余（元）
          </Label>
          <Label color="white" bold size={40}>
            {money(totalIncome - expense)}
          </Label>
          <View style={s.spread}>
            {[
              ["收入", totalIncome],
              ["支出", expense],
            ].map(([k, v]) => (
              <View key={k}>
                <Label color="white" size={12}>
                  {k}
                </Label>
                <Label color="white" bold>
                  {money(Number(v))}
                </Label>
              </View>
            ))}
          </View>
          <Label color="white" size={12}>
            本月预算 {money(l.budget)}　　　　　　　　 已用{" "}
            {Math.round((expense / l.budget) * 100)}%
          </Label>
          <View style={s.track}>
            <View
              style={{
                width: `${Math.min(100, (expense / l.budget) * 100)}%`,
                height: 5,
                backgroundColor: "white",
              }}
            />
          </View>
        </View>
        <View style={s.actions}>
          {[
            ["＋", "记一笔", "add", green],
            ["图", "截图导入", "import", colors[1]],
            ["¥", "发起结算", "settle", colors[0]],
            ["邀", "邀请成员", "members", colors[3]],
          ].map(([i, t, p, c]) => (
            <Tap key={p} style={s.center} onPress={() => go(p)}>
              <Badge icon={i} color={c} square />
              <Label size={12}>{t}</Label>
            </Tap>
          ))}
        </View>
        <Tap onPress={() => go("records")} style={[s.band, s.spread]}>
          <Label size={12} color={gray}>
            最近记录
          </Label>
          <Label size={12}>查看全部</Label>
        </Tap>
        {l.entries
          .filter((e) => !["已撤回", "已作废"].includes(e.status))
          .slice(0, 4)
          .map(entry)}
      </>
    );
  } else if (page === "records") {
    const shown = l.entries.filter(
      (e) =>
        filter === "全部" ||
        (filter === "收入"
          ? e.amount > 0
          : filter === "支出"
            ? e.amount < 0
            : e.status === filter),
    );
    content = (
      <>
        <Row
          title="2026年10月"
          end={"支出 " + money(expense) + " · 收入 " + money(totalIncome)}
        />
        {chips(["全部", "已入账", "草稿", "已撤回"], filter, setFilter)}
        {panel === "filter" &&
          chips(["全部", "收入", "支出", "已作废"], filter, setFilter)}
        {shown.map((e, i) => (
          <React.Fragment key={i}>
            {shown[i - 1]?.date !== e.date && <Band>{e.date}</Band>}
            {entry(e, i)}
          </React.Fragment>
        ))}
        {!shown.length && <Band>暂无记录</Band>}
      </>
    );
  } else if (page === "add") {
    content = (
      <>
        {chips(["支出", "收入"], income ? "收入" : "支出", (x) => {
          setIncome(x === "收入");
          setCat(x === "收入" ? "薪资" : "餐饮");
        })}
        <View style={s.block}>
          <Label size={40} bold>
            ¥ {amount || "0"}
          </Label>
        </View>
        <View style={s.grid}>
          {(income ? ["薪资", "奖金", "其他"] : categories).map((c, i) => (
            <Tap
              key={c}
              style={[s.center, { width: "20%", paddingVertical: 7 }]}
              onPress={() => setCat(c)}
            >
              <Badge
                icon={c[0]}
                color={cat === c ? green : colors[i]}
                square={cat === c}
              />
              <Label size={12}>{c}</Label>
            </Tap>
          ))}
        </View>
        <View style={s.row}>
          <Label>备注</Label>
          {input(note, setNote, "备注")}
        </View>
        <View style={s.row}>
          <Label>时间</Label>
          {input(time, setTime, "时间")}
        </View>
        <View style={s.row}>
          <Label>交易单号</Label>
          {input(serial, setSerial, "选填，同账本内不可重复")}
        </View>
        <Row
          title="从截图导入"
          end="最多 9 张，需确认 ›"
          onPress={() => go("import")}
        />
        {error && <Band>{error}</Band>}
      </>
    );
    footer = (
      <View style={{ flexDirection: "row", backgroundColor: "white" }}>
        <View style={[s.grid, { flex: 3 }]}>
          {["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "清空"].map(
            (k) => (
              <Tap
                key={k}
                style={s.key}
                onPress={() => {
                  const next = (editingAmount ? amount : "") + k;
                  setEditingAmount(true);
                  if (k === "清空") setAmount("");
                  else if (/^\d*(\.\d{0,2})?$/.test(next)) setAmount(next);
                }}
              >
                <Label size={21}>{k}</Label>
              </Tap>
            ),
          )}
        </View>
        <View style={{ flex: 1 }}>
          <Tap
            style={[s.center, { height: 45 }]}
            onPress={() => { setEditingAmount(true); setAmount((a) => a.slice(0, -1)); }}
          >
            <Label>删除</Label>
          </Tap>
          <Tap
            style={[s.center, { backgroundColor: green, flex: 1 }]}
            onPress={() => save("已入账")}
          >
            <Label color="white">提交入账</Label>
          </Tap>
        </View>
      </View>
    );
  } else if (page === "settle") {
    content = (
      <>
        <Row title="结算周期" end="2026年10月1日 – 10月31日" />
        <View style={[s.block, s.center, { paddingVertical: 22 }]}>
          <Label color={gray} size={12}>
            本期总支出（元）
          </Label>
          <Label size={42} bold>
            {money(expense)}
          </Label>
          <Label size={12} color={gray}>
            3 位成员 · 人均 {money(expense / 3)}
          </Label>
        </View>
        <Band>成员结算</Band>
        {["我", "小林", "小王"].map((n, i) => (
          <Row
            key={n}
            title={n}
            icon={n.slice(-1)}
            color={[green, colors[1], colors[0]][i]}
            square
            detail={"已付 " + money([2100 + expense - 4280, 1380, 800][i])}
            end={
              ([2100 + expense - 4280, 1380, 800][i] >= expense / 3
                ? "+"
                : "") +
              money([2100 + expense - 4280, 1380, 800][i] - expense / 3)
            }
          />
        ))}
        <Band>结算后，本期相关记录将被锁定，不可再撤回或作废。</Band>
        {panel === "history" && (
          <Row title={l.settled ? "10月结算已完成" : "暂无历史结算"} />
        )}
      </>
    );
    footer = (
      <Button
        title={l.settled ? "已完成结算" : "确认结算"}
        action={() => l.setSettled(true)}
      />
    );
  } else if (page === "me") {
    content = (
      <>
        <Row
          title={l.user}
          icon="明"
          color={green}
          square
          detail={"邀请码：FAM-7K2Q\n家庭账本 · 所有者"}
        />
        {[
          ["人", "成员管理", "3 人", "members"],
          [
            "预",
            "预算与储蓄目标",
            "已用 " + Math.round((expense / l.budget) * 100) + "%",
            "budget",
          ],
          ["通", "站内通知", l.read ? "已读" : "3 条未读", "notify"],
          ["志", "操作日志", "", "log"],
          ["设", "账本设置", "", "settings"],
        ].map(([i, t, e, p], j) => (
          <Row
            key={p}
            icon={i}
            color={[colors[1], colors[0], colors[2], colors[3], gray][j]}
            square
            title={t}
            end={e + "　›"}
            onPress={() => (p === "settings" ? toggle(p) : go(p))}
          />
        ))}
        {panel === "settings" && <Row title="账本名称" end="家庭账本" />}
        <Tap style={s.block} onPress={() => go("login")}>
          <Text style={{ textAlign: "center", color: "#e75d65" }}>
            退出登录
          </Text>
        </Tap>
      </>
    );
  } else if (page === "members") {
    content = (
      <>
        <Band>共 3 人</Band>
        {[l.user + "（我）", "小林", "小王"].map((n, i) => (
          <Row
            key={n}
            icon={["明", "林", "王"][i]}
            square
            color={[green, colors[1], colors[0]][i]}
            title={n}
            detail={"10月" + (i === 2 ? 3 : 1) + "日加入"}
            end={["所有者", "管理员", "成员"][i]}
          />
        ))}
        <Band>邀请</Band>
        <View style={s.row}>
          <Label>邀请码</Label>
          <Text selectable>FAM-7K2Q</Text>
        </View>
        {panel === "invite" && (
          <Band>长按邀请码复制，分享给成员加入账本。</Band>
        )}
      </>
    );
  } else if (page === "budget") {
    content = (
      <>
        <Band>月度预算 · 2026年10月</Band>
        <View style={s.block}>
          <Label size={12}>已支出 / 预算</Label>
          <Label size={26} bold>
            {money(4980 + expense - 4280)}　/ {money(l.budget)}
          </Label>
          <Meter ratio={(4980 + expense - 4280) / l.budget} />
        </View>
        <Row
          title="修改本月预算"
          end={money(l.budget) + " ›"}
          onPress={() => {
            setDraft(String(l.budget));
            toggle("edit");
          }}
        />
        {panel === "edit" && (
          <>
            {input(draft, setDraft, "预算金额")}
            <Button
              title="保存预算"
              action={() => {
                if (Number(draft) > 0 && Number.isFinite(Number(draft))) {
                  l.setBudget(Number(draft));
                  setPanel("");
                }
              }}
            />
          </>
        )}
        <Row title="提醒阈值" end="80% / 100%" />
        <Band>仅所有者与管理员可修改；累计口径为“已入账”支出。</Band>
        <Band>我的攒钱目标 · 本月</Band>
        <View style={s.block}>
          <Row title="可花额度" end="800.00" />
          <Meter ratio={0.45} />
          <Label size={12} color={gray}>
            已花 360.00　　　　　　　　　剩余 440.00
          </Label>
          <Row title={"忍住没买 " + l.resisted + " 次"} end="累计省 189.00" />
          <Button
            title="记一次“忍住没买”"
            action={() => l.setResisted((n) => n + 1)}
          />
        </View>
      </>
    );
  } else if (page === "notify" || page === "log") {
    const notices = [
      ["结算完成", "10月结算已完成，你应收 673.33 元", "刚刚"],
      ["预算已用 80%", "家庭账本本月预算已用 83%", "今天"],
      [
        "记录被修改",
        "小林修改了你的“超市日用品”，金额 256.40 → 265.40",
        "昨天",
      ],
      ["记录被作废", "小林作废了你的“打车”记录", "10-29"],
      ["角色变更", "你已被设为管理员", "10-02"],
    ];
    const logs = [
      ["小明 发起结算", "10月1日–10月31日 · 3 人 · 12 条记录", "11-01 09:12"],
      ["小林 修改记录", "超市日用品 256.40 → 265.40", "10-31 20:30"],
      ["我 提交入账", "晚餐 -128.00", "10-31 18:42"],
      ["小林 作废记录", "打车 -42.00", "10-29 22:15"],
      ["小王 撤回记录", "电费 -46.00", "10-29 09:40"],
      ["小明 生成邀请码", "FAM-7K2Q，7 天有效", "10-03 08:00"],
    ];
    content = (
      <>
        {page === "log" &&
          chips(["全部", "小明", "小林", "我", "小王"], filter, setFilter)}
        {(page === "notify"
          ? notices
          : logs.filter((r) => filter === "全部" || r[0].startsWith(filter))
        ).map(([t, d, e], i) => (
          <Row
            key={t}
            icon={t.split(" ").pop()![0]}
            color={[colors[0], colors[2], colors[1], gray, colors[3], green][i]}
            title={t + (page === "notify" && !l.read && i < 3 ? " •" : "")}
            detail={d}
            end={e}
          />
        ))}
        <Band>
          {page === "log"
            ? "只读页。不可修改或删除，随账本永久保留。"
            : "已读消息会保留在通知列表中。"}
        </Band>
      </>
    );
  } else if (page === "import") {
    content = (
      <>
        <View style={s.actions}>
          {["支付1", "支付2", "转账", "＋"].map((t) => (
            <View key={t} style={s.thumb}>
              <Label color={green}>{t}</Label>
            </View>
          ))}
        </View>
        <Band>已选 3 / 9 张 · 支持 jpg、png，单张不超过 10MB</Band>
        <Band>识别结果（共 3 条） · 生成后均为草稿，需核对再提交</Band>
        {initial.slice(0, 2).map(entry)}
        <Row
          title="图片3 转账"
          icon="?"
          detail="未能识别金额"
          end="手动录入 ›"
          onPress={() => go("add")}
        />
        {panel === "history" && (
          <Band>{imported ? "已保存 2 条草稿" : "暂无导入历史"}</Band>
        )}
      </>
    );
    footer = (
      <Button
        title={imported ? "查看草稿" : "保存 2 条为草稿"}
        action={() => {
          if (!imported) {
            l.setEntries((old) => [
              ...initial.slice(0, 2).map((e) => ({ ...e, status: "草稿" })),
              ...old,
            ]);
            setImported(true);
          } else go("records");
        }}
      />
    );
  } else if (page === "login") {
    content = (
      <View
        style={{
          padding: 24,
          gap: 15,
          backgroundColor: "white",
          flexGrow: 1,
          justifyContent: "center",
        }}
      >
        <View style={s.center}>
          <Badge icon="雍" square />
          <Label bold size={24}>
            南雍记账
          </Label>
          <Label color={gray}>记住我们生活点滴</Label>
        </View>
        {chips(["登录", "注册"], register ? "注册" : "登录", (x) =>
          setRegister(x === "注册"),
        )}
        {input(username, setUsername, "用户名")}
        {input(password, setPassword, "密码", true)}
        {error && <Label color="#ed6060">{error}</Label>}
        <Button
          title={register ? "注册" : "登录"}
          action={() => {
            if (!username.trim() || !password) {
              setError("请输入用户名和密码");
              return;
            }
            l.setUser(username.trim());
            go("home");
          }}
        />
        <Row
          title="有邀请码？"
          end="加入账本 ›"
          onPress={() => toggle("join")}
        />
        {panel === "join" && input(draft, setDraft, "邀请码")}
      </View>
    );
  } else content = <Button title="返回概览" action={() => go("home")} />;
  const sub = ["members", "budget", "notify", "log"].includes(page);
  return (
    <SafeAreaView style={s.safe}>
      <View style={s.shell}>
        {!["login", "me"].includes(page) && (
          <View style={s.header}>
            <Tap style={s.left} onPress={sub ? () => go("me") : back}>
              <Label color="#666">
                {sub
                  ? "‹ 我的"
                  : ["import", "add"].includes(page)
                    ? "取消"
                    : ""}
              </Label>
            </Tap>
            <Label bold size={17}>
              {titles[page]}
            </Label>
            {headerAction[page] && (
              <Tap style={s.right} onPress={headerAction[page][1]}>
                <Label color={green}>{headerAction[page][0]}</Label>
              </Tap>
            )}
          </View>
        )}
        <ScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ flexGrow: 1 }}
        >
          {content}
        </ScrollView>
        {footer}
        {page !== "login" && (
          <View style={s.nav}>
            {tabs.map(([p, i, t]) => (
              <Tap
                key={p}
                style={[s.center, { flex: 1 }]}
                onPress={() => go(p)}
              >
                <Label bold size={23} color={active === p ? green : "#666"}>
                  {i}
                </Label>
                <Label size={11} color={active === p ? green : "#666"}>
                  {t}
                </Label>
              </Tap>
            ))}
          </View>
        )}
      </View>
    </SafeAreaView>
  );
}
const s = StyleSheet.create({
  safe: { flex: 1, backgroundColor: bg },
  shell: {
    width: "100%",
    maxWidth: 520,
    alignSelf: "center",
    flex: 1,
    backgroundColor: bg,
  },
  header: {
    height: 45,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "#fafafa",
  },
  left: { position: "absolute", left: 14, paddingVertical: 8 },
  right: { position: "absolute", right: 14, paddingVertical: 8 },
  row: {
    minHeight: 48,
    backgroundColor: "white",
    paddingHorizontal: 15,
    paddingVertical: 11,
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderColor: "#ddd",
  },
  badge: {
    width: 36,
    height: 36,
    alignItems: "center",
    justifyContent: "center",
  },
  center: { alignItems: "center", justifyContent: "center", gap: 4 },
  band: { paddingHorizontal: 15, paddingVertical: 8 },
  block: { backgroundColor: "white", padding: 16, gap: 10, marginVertical: 4 },
  hero: { backgroundColor: green, padding: 18, gap: 9 },
  spread: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  track: {
    backgroundColor: "#ddd",
    height: 5,
    borderRadius: 4,
    overflow: "hidden",
  },
  nav: {
    backgroundColor: "#fafafa",
    borderTopWidth: StyleSheet.hairlineWidth,
    borderColor: "#ddd",
    flexDirection: "row",
    paddingVertical: 8,
  },
  actions: {
    flexDirection: "row",
    justifyContent: "space-around",
    backgroundColor: "white",
    paddingVertical: 17,
    marginTop: 6,
  },
  chips: {
    flexDirection: "row",
    justifyContent: "space-around",
    paddingVertical: 12,
    backgroundColor: "white",
  },
  grid: { flexDirection: "row", flexWrap: "wrap", backgroundColor: "white" },
  key: {
    width: "33.333%",
    height: 45,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#ddd",
  },
  button: {
    backgroundColor: green,
    alignItems: "center",
    padding: 14,
    margin: 12,
    borderRadius: 5,
  },
  input: {
    backgroundColor: "white",
    padding: 8,
    minWidth: 80,
    flexShrink: 1,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderColor: "#ccc",
  },
  thumb: {
    backgroundColor: "#e2f3ea",
    width: 60,
    height: 60,
    alignItems: "center",
    justifyContent: "center",
  },
});
