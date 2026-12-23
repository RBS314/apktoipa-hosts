// iOS host for converted web-based APKs (Cordova, Capacitor, WebView and website apps).
// Serves www/ from app://localhost/ and answers the JavaScript bridge in shim.js.
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <Network/Network.h>
#import <sqlite3.h>
#import <sys/utsname.h>

static NSDictionary *gConfig;
static NSString *const kOrigin = @"app://localhost";

static NSString *Home(void) { return NSHomeDirectory(); }

static void Log(NSString *line) {
    NSLog(@"[a2i] %@", line);
    static NSFileHandle *h;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSString *p = [Home() stringByAppendingPathComponent:@"Documents/a2i.log"];
        [NSFileManager.defaultManager createFileAtPath:p contents:nil attributes:nil];
        h = [NSFileHandle fileHandleForWritingAtPath:p];
    });
    [h writeData:[[line stringByAppendingString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding]];
}

static NSString *Mime(NSString *ext) {
    static NSDictionary *m;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ m = @{
        @"html":@"text/html", @"htm":@"text/html", @"xhtml":@"application/xhtml+xml", @"js":@"text/javascript",
        @"mjs":@"text/javascript", @"css":@"text/css", @"json":@"application/json", @"map":@"application/json",
        @"webmanifest":@"application/manifest+json", @"wasm":@"application/wasm", @"xml":@"text/xml",
        @"txt":@"text/plain", @"csv":@"text/csv", @"svg":@"image/svg+xml", @"png":@"image/png", @"jpg":@"image/jpeg",
        @"jpeg":@"image/jpeg", @"gif":@"image/gif", @"webp":@"image/webp", @"avif":@"image/avif", @"bmp":@"image/bmp",
        @"ico":@"image/x-icon", @"mp3":@"audio/mpeg", @"m4a":@"audio/mp4", @"aac":@"audio/aac", @"ogg":@"audio/ogg",
        @"oga":@"audio/ogg", @"opus":@"audio/ogg", @"wav":@"audio/wav", @"flac":@"audio/flac", @"mp4":@"video/mp4",
        @"m4v":@"video/mp4", @"webm":@"video/webm", @"mov":@"video/quicktime", @"woff":@"font/woff",
        @"woff2":@"font/woff2", @"ttf":@"font/ttf", @"otf":@"font/otf", @"eot":@"application/vnd.ms-fontobject",
        @"pdf":@"application/pdf", @"zip":@"application/zip" }; });
    return m[ext.lowercaseString] ?: @"application/octet-stream";
}

#pragma mark - app:// file server

@interface Files : NSObject <WKURLSchemeHandler>
@end
@implementation Files
- (NSString *)resolve:(NSString *)path {
    NSString *www = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"www"], *root = www, *rel = path;
    for (NSString *pre in @[@"/_capacitor_file_/", @"/_a2i_file_/"])
        if ([path hasPrefix:pre]) { root = Home(); rel = [path substringFromIndex:pre.length - 1]; }
    NSString *full;
    if (root != www) {
        full = rel.stringByStandardizingPath;
        NSString *home = root.stringByStandardizingPath;
        if (![full hasPrefix:[home stringByAppendingString:@"/"]]) return nil;
    } else {
        full = [www stringByAppendingPathComponent:rel].stringByStandardizingPath;
        if (![full hasPrefix:www.stringByStandardizingPath]) return nil;
    }
    BOOL dir = NO;
    BOOL there = [NSFileManager.defaultManager fileExistsAtPath:full isDirectory:&dir];
    if (there && dir) {
        full = [full stringByAppendingPathComponent:@"index.html"];
        there = [NSFileManager.defaultManager fileExistsAtPath:full];
    }
    if (there) return full;
    // Client-side routes such as /settings fall back to the start page, as Capacitor does.
    if (root == www && [gConfig[@"kind"] isEqual:@"capacitor"] && rel.pathExtension.length == 0)
        return [www stringByAppendingPathComponent:@"index.html"];
    return nil;
}
- (void)webView:(WKWebView *)w startURLSchemeTask:(id<WKURLSchemeTask>)t {
    NSURL *url = t.request.URL;
    NSString *file = [self resolve:url.path.length ? url.path : @"/"];
    NSData *data = file ? [NSData dataWithContentsOfFile:file options:NSDataReadingMappedIfSafe error:nil] : nil;
    NSMutableDictionary *h = [@{@"Access-Control-Allow-Origin":@"*", @"Cache-Control":@"no-cache"} mutableCopy];
    NSInteger status = 200;
    if (!data) {
        if (![url.path isEqual:@"/favicon.ico"]) Log([@"404 " stringByAppendingString:url.path ?: @""]);
        status = 404;
        data = [@"Not found" dataUsingEncoding:NSUTF8StringEncoding];
        h[@"Content-Type"] = @"text/plain";
    } else {
        NSString *mime = Mime(file.pathExtension);
        BOOL text = [mime hasPrefix:@"text/"] || [mime hasSuffix:@"json"];
        h[@"Content-Type"] = text ? [mime stringByAppendingString:@"; charset=utf-8"] : mime;
        h[@"Accept-Ranges"] = @"bytes";
        NSString *range = [t.request valueForHTTPHeaderField:@"Range"];
        if ([range hasPrefix:@"bytes="] && data.length) {
            NSArray *p = [[range substringFromIndex:6] componentsSeparatedByString:@"-"];
            unsigned long long total = data.length, a = 0, b = total - 1;
            NSString *from = p[0], *to = p.count > 1 ? p[1] : @"";
            if (from.length == 0) { unsigned long long n = MIN((unsigned long long)to.longLongValue, total); a = total - n; }
            else {
                a = from.longLongValue;
                // Open-ended requests for big media are answered in pieces to keep memory flat.
                b = to.length ? MIN((unsigned long long)to.longLongValue, total - 1) : MIN(a + (8 << 20) - 1, total - 1);
            }
            if (a > b) {
                status = 416;
                h[@"Content-Range"] = [NSString stringWithFormat:@"bytes */%llu", total];
                data = NSData.data;
            } else {
                status = 206;
                h[@"Content-Range"] = [NSString stringWithFormat:@"bytes %llu-%llu/%llu", a, b, total];
                data = [data subdataWithRange:NSMakeRange(a, b - a + 1)];
            }
        }
    }
    h[@"Content-Length"] = @(data.length).stringValue;
    // Everything is delivered before returning, so the task can't be stopped half-way.
    [t didReceiveResponse:[[NSHTTPURLResponse alloc] initWithURL:url statusCode:status HTTPVersion:@"HTTP/1.1" headerFields:h]];
    [t didReceiveData:data];
    [t didFinish];
}
- (void)webView:(WKWebView *)w stopURLSchemeTask:(id<WKURLSchemeTask>)t {}
@end

#pragma mark - Host

typedef void (^Reply)(id value, NSString *error);

@interface Host : UIViewController <WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandlerWithReply>
@property WKWebView *web;
@property UIView *cover;
@property BOOL barHidden, lightBar, fullscreen;
@property UIInterfaceOrientationMask mask;
@property NSArray<NSLayoutConstraint *> *insets;
@property NSMutableDictionary<NSString *, NSValue *> *dbs;
@property dispatch_queue_t work;
@property nw_path_monitor_t monitor;
@property NSString *connection;
@end

@implementation Host
- (BOOL)prefersStatusBarHidden { return self.barHidden; }
- (UIStatusBarStyle)preferredStatusBarStyle {
    return self.lightBar ? UIStatusBarStyleLightContent : UIStatusBarStyleDarkContent;
}
- (UIInterfaceOrientationMask)supportedInterfaceOrientations { return self.mask; }
- (UIInterfaceOrientationMask)maskFor:(NSString *)o {
    if ([o hasPrefix:@"portrait"]) return UIInterfaceOrientationMaskPortrait;
    if ([o hasPrefix:@"landscape"]) return UIInterfaceOrientationMaskLandscape;
    return UIInterfaceOrientationMaskAllButUpsideDown;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.work = dispatch_queue_create("a2i.work", DISPATCH_QUEUE_SERIAL);
    self.dbs = [NSMutableDictionary new];
    self.connection = @"wifi";
    self.view.backgroundColor = UIColor.blackColor;
    self.lightBar = YES;
    self.mask = [self maskFor:gConfig[@"orientation"]];
    self.fullscreen = self.barHidden = [gConfig[@"fullscreen"] boolValue];

    WKWebViewConfiguration *c = [WKWebViewConfiguration new];
    c.allowsInlineMediaPlayback = YES;
    c.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeNone;
    c.preferences.javaScriptCanOpenWindowsAutomatically = YES;
    BOOL bundled = [self startURL].host && [[self startURL].scheme isEqual:@"app"];
    // Android serves bundled pages without cross-origin limits (or with a whitelisted origin).
    // Only the app's own bundled pages get the same treatment; websites keep normal rules.
    SEL sec = NSSelectorFromString(@"_setWebSecurityEnabled:");
    if (bundled && [c.preferences respondsToSelector:sec]) {
        void (*set)(id, SEL, BOOL) = (void *)[c.preferences methodForSelector:sec];
        set(c.preferences, sec, NO);
    }
    [c setURLSchemeHandler:[Files new] forURLScheme:@"app"];
    // The bridge reaches files and settings, so it is offered to bundled pages only.
    if (bundled) {
        [c.userContentController addScriptMessageHandlerWithReply:self contentWorld:WKContentWorld.pageWorld name:@"a2i"];
        [c.userContentController addUserScript:[[WKUserScript alloc] initWithSource:[self bootstrap]
            injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    }

    WKWebView *w = self.web = [[WKWebView alloc] initWithFrame:CGRectZero configuration:c];
    w.navigationDelegate = self;
    w.UIDelegate = self;
    w.scrollView.bounces = !bundled;
    w.scrollView.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;
    w.allowsBackForwardNavigationGestures = !bundled;
    w.translatesAutoresizingMaskIntoConstraints = NO;
    if (@available(iOS 16.4, *)) w.inspectable = YES;
    [self.view addSubview:w];
    [self layout];

    self.cover = [UIView new];
    self.cover.backgroundColor = UIColor.blackColor;
    self.cover.frame = self.view.bounds;
    self.cover.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    UIActivityIndicatorView *spin = [[UIActivityIndicatorView alloc] initWithActivityIndicatorStyle:UIActivityIndicatorViewStyleLarge];
    spin.color = UIColor.whiteColor;
    spin.center = self.cover.center;
    spin.autoresizingMask = 0x2D;
    [spin startAnimating];
    [self.cover addSubview:spin];
    [self.view addSubview:self.cover];
    // Never let a page that forgets to finish loading hide the app.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 6 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ [self uncover]; });

    if (bundled) {   // Left-edge swipe stands in for Android's Back button.
        UIScreenEdgePanGestureRecognizer *g = [[UIScreenEdgePanGestureRecognizer alloc] initWithTarget:self action:@selector(edge:)];
        g.edges = UIRectEdgeLeft;
        [w addGestureRecognizer:g];
        [w.scrollView.panGestureRecognizer requireGestureRecognizerToFail:g];
    }
    NSNotificationCenter *n = NSNotificationCenter.defaultCenter;
    [n addObserver:self selector:@selector(paused) name:UIApplicationDidEnterBackgroundNotification object:nil];
    [n addObserver:self selector:@selector(resumed) name:UIApplicationWillEnterForegroundNotification object:nil];
    [n addObserver:self selector:@selector(kbShow:) name:UIKeyboardWillShowNotification object:nil];
    [n addObserver:self selector:@selector(kbHide) name:UIKeyboardWillHideNotification object:nil];
    [n addObserver:self selector:@selector(battery) name:UIDeviceBatteryLevelDidChangeNotification object:nil];
    [n addObserver:self selector:@selector(battery) name:UIDeviceBatteryStateDidChangeNotification object:nil];
    [AVAudioSession.sharedInstance setCategory:AVAudioSessionCategoryPlayback
                                   withOptions:AVAudioSessionCategoryOptionMixWithOthers error:nil];
    __weak Host *me = self;
    self.monitor = nw_path_monitor_create();
    nw_path_monitor_set_queue(self.monitor, dispatch_get_main_queue());
    nw_path_monitor_set_update_handler(self.monitor, ^(nw_path_t p) {
        NSString *now = nw_path_get_status(p) != nw_path_status_satisfied ? @"none"
            : nw_path_uses_interface_type(p, nw_interface_type_cellular) ? @"cellular" : @"wifi";
        if ([now isEqual:me.connection]) return;
        me.connection = now;
        [me event:@"network" data:@{@"type":now}];
    });
    nw_path_monitor_start(self.monitor);
    Log([@"start " stringByAppendingString:[self startURL].absoluteString]);
    [w loadRequest:[NSURLRequest requestWithURL:[self startURL]]];
}

- (NSURL *)startURL {
    NSString *u = gConfig[@"url"];
    if ([u isKindOfClass:NSString.class] && u.length) return [NSURL URLWithString:u];
    NSString *s = gConfig[@"start"] ?: @"index.html";
    if ([s hasPrefix:@"http://"] || [s hasPrefix:@"https://"]) {
        NSURL *remote = [NSURL URLWithString:s];
        if (![remote.host isEqual:@"localhost"]) return remote;
        s = remote.path;
    }
    while ([s hasPrefix:@"/"]) s = [s substringFromIndex:1];
    // Capacitor routers read location.pathname and expect "/", not "/index.html".
    if ([gConfig[@"kind"] isEqual:@"capacitor"]) s = @"";
    return [NSURL URLWithString:[NSString stringWithFormat:@"%@/%@", kOrigin, s]];
}

- (NSString *)read:(NSString *)rel {
    return [NSString stringWithContentsOfFile:[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:rel]
                                     encoding:NSUTF8StringEncoding error:nil];
}

- (NSString *)bootstrap {
    struct utsname u;
    uname(&u);
    UIDevice *d = UIDevice.currentDevice;
    d.batteryMonitoringEnabled = YES;
    NSDictionary *env = @{@"config":gConfig, @"home":Home(), @"model":@(u.machine), @"osVersion":d.systemVersion,
        @"deviceName":d.name, @"uuid":d.identifierForVendor.UUIDString ?: @"", @"ipad":@(d.userInterfaceIdiom == UIUserInterfaceIdiomPad)};
    NSString *json = [[NSString alloc] initWithData:[NSJSONSerialization dataWithJSONObject:env options:0 error:nil] encoding:NSUTF8StringEncoding];
    NSMutableString *s = [NSMutableString stringWithFormat:@"window.__a2iEnv=%@;\n%@\n;", json, [self read:@"shim.js"]];
    if ([gConfig[@"kind"] isEqual:@"capacitor"]) {
        NSString *bridge = [self read:@"native-bridge.js"];
        if (bridge) [s appendFormat:@"%@\n;", bridge];
        [s appendString:@"window.__a2iCapacitorReady&&window.__a2iCapacitorReady();\n"];
        NSString *cordova = [self read:@"www/cordova.js"];
        if (cordova.length > 200) {   // Capacitor writes an empty stub when no Cordova plugin is used
            [s appendFormat:@"%@\n;", cordova];
            for (NSString *f in [[NSFileManager.defaultManager enumeratorAtPath:[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"www/plugins"]] allObjects])
                if ([f.pathExtension isEqual:@"js"]) [s appendFormat:@"%@\n;", [self read:[@"www/plugins" stringByAppendingPathComponent:f]] ?: @""];
            [s appendFormat:@"%@\n;", [self read:@"www/cordova_plugins.js"] ?: @""];
        }
    }
    return s;
}

- (void)layout {
    if (self.insets) [NSLayoutConstraint deactivateConstraints:self.insets];
    UIView *v = self.view, *w = self.web;
    UILayoutGuide *g = v.safeAreaLayoutGuide;
    BOOL full = self.fullscreen;
    self.insets = @[[w.topAnchor constraintEqualToAnchor:full ? v.topAnchor : g.topAnchor],
                    [w.bottomAnchor constraintEqualToAnchor:full ? v.bottomAnchor : g.bottomAnchor],
                    [w.leadingAnchor constraintEqualToAnchor:full ? v.leadingAnchor : g.leadingAnchor],
                    [w.trailingAnchor constraintEqualToAnchor:full ? v.trailingAnchor : g.trailingAnchor]];
    [NSLayoutConstraint activateConstraints:self.insets];
}
- (void)uncover {
    if (!self.cover) return;
    UIView *c = self.cover;
    self.cover = nil;
    [UIView animateWithDuration:0.2 animations:^{ c.alpha = 0; } completion:^(BOOL f) { [c removeFromSuperview]; }];
}

#pragma mark events to JavaScript

- (void)event:(NSString *)name data:(id)data {
    NSData *j = [NSJSONSerialization dataWithJSONObject:@[name, data ?: @{}] options:0 error:nil];
    [self.web evaluateJavaScript:[NSString stringWithFormat:@"window.__a2iEvent&&window.__a2iEvent.apply(null,%@)",
        [[NSString alloc] initWithData:j encoding:NSUTF8StringEncoding]] completionHandler:nil];
}
- (void)paused { [self event:@"pause" data:nil]; }
- (void)resumed { [self event:@"resume" data:nil]; }
- (void)kbShow:(NSNotification *)n {
    [self event:@"keyboardShow" data:@{@"height":@([n.userInfo[UIKeyboardFrameEndUserInfoKey] CGRectValue].size.height)}];
}
- (void)kbHide { [self event:@"keyboardHide" data:nil]; }
- (NSDictionary *)batteryInfo {
    UIDevice *d = UIDevice.currentDevice;
    return @{@"level":@(d.batteryLevel < 0 ? 1 : d.batteryLevel),
             @"charging":@(d.batteryState == UIDeviceBatteryStateCharging || d.batteryState == UIDeviceBatteryStateFull)};
}
- (void)battery { [self event:@"battery" data:[self batteryInfo]]; }
- (void)edge:(UIScreenEdgePanGestureRecognizer *)g {
    if (g.state == UIGestureRecognizerStateEnded && [g translationInView:self.view].x > 60) [self event:@"back" data:nil];
}

#pragma mark navigation

- (BOOL)allowed:(NSURL *)u {
    NSURL *s = [self startURL];
    if ([u.host isEqual:s.host]) return YES;
    if ([s.scheme hasPrefix:@"http"]) {   // same site, e.g. www.example.com -> login.example.com
        NSArray *p = [s.host componentsSeparatedByString:@"."];
        if (p.count > 2) p = [p subarrayWithRange:NSMakeRange(1, p.count - 1)];
        if ([u.host hasSuffix:[@"." stringByAppendingString:[p componentsJoinedByString:@"."]]]) return YES;
        return [u.host isEqual:[p componentsJoinedByString:@"."]];
    }
    for (NSString *raw in gConfig[@"allow"]) {
        NSString *pat = raw;
        if ([pat isEqual:@"*"]) return YES;
        NSRange r = [pat rangeOfString:@"://"];
        if (r.length) pat = [pat substringFromIndex:NSMaxRange(r)];
        pat = [pat componentsSeparatedByString:@"/"].firstObject;
        if ([[NSPredicate predicateWithFormat:@"SELF LIKE[c] %@", pat] evaluateWithObject:u.host ?: @""]) return YES;
    }
    return NO;
}
- (void)external:(NSURL *)u {
    NSString *s = u.absoluteString;
    if ([u.scheme isEqual:@"market"])
        u = [NSURL URLWithString:[s stringByReplacingOccurrencesOfString:@"market://" withString:@"https://play.google.com/store/apps/"]];
    if ([u.scheme isEqual:@"intent"]) {
        NSRange r = [s rangeOfString:@"S.browser_fallback_url="];
        if (!r.length) return;
        s = [[s substringFromIndex:NSMaxRange(r)] componentsSeparatedByString:@";"].firstObject;
        u = [NSURL URLWithString:s.stringByRemovingPercentEncoding ?: @""];
    }
    if (u) [UIApplication.sharedApplication openURL:u options:@{} completionHandler:nil];
}
- (void)webView:(WKWebView *)w decidePolicyForNavigationAction:(WKNavigationAction *)a decisionHandler:(void (^)(WKNavigationActionPolicy))done {
    NSURL *u = a.request.URL;
    NSString *s = u.absoluteString;
    BOOL main = a.targetFrame ? a.targetFrame.isMainFrame : YES;
    BOOL bundled = [[self startURL].scheme isEqual:@"app"];
    if ([@[@"app", @"about", @"blob", @"data"] containsObject:u.scheme]) return done(WKNavigationActionPolicyAllow);
    if (bundled) {   // Addresses the page had on Android
        for (NSString *p in @[@"file:///android_asset/www/", @"file:///android_asset/", @"https://localhost/",
                              @"http://localhost/", @"https://appassets.androidplatform.net/assets/"])
            if ([s hasPrefix:p]) {
                done(WKNavigationActionPolicyCancel);
                [w loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:
                    [NSString stringWithFormat:@"%@/%@", kOrigin, [s substringFromIndex:p.length]]]]];
                return;
            }
    }
    if ([u.scheme hasPrefix:@"http"]) {
        // A bundled app may only leave its pages for hosts it whitelisted; others open in Safari.
        if (!main || [self allowed:u] || (!bundled && a.navigationType != WKNavigationTypeLinkActivated))
            return done(WKNavigationActionPolicyAllow);
    }
    done(WKNavigationActionPolicyCancel);
    [self external:u];
}
- (void)webView:(WKWebView *)w didFinishNavigation:(WKNavigation *)n {
    Log([@"loaded " stringByAppendingString:w.URL.absoluteString ?: @""]);
    [self uncover];
}
- (void)failed:(NSError *)e {
    if (e.code == NSURLErrorCancelled || e.code == 102) return;
    Log([@"load failed: " stringByAppendingString:e.localizedDescription]);
    [self uncover];
    UIAlertController *a = [UIAlertController alertControllerWithTitle:@"Couldn't load" message:e.localizedDescription
                                                        preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"Try again" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) {
        [self.web loadRequest:[NSURLRequest requestWithURL:[self startURL]]]; }]];
    [self presentViewController:a animated:YES completion:nil];
}
- (void)webView:(WKWebView *)w didFailProvisionalNavigation:(WKNavigation *)n withError:(NSError *)e { [self failed:e]; }
- (void)webView:(WKWebView *)w didFailNavigation:(WKNavigation *)n withError:(NSError *)e { [self failed:e]; }
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)w { Log(@"web process ended, reloading"); [w reload]; }
- (WKWebView *)webView:(WKWebView *)w createWebViewWithConfiguration:(WKWebViewConfiguration *)c
   forNavigationAction:(WKNavigationAction *)a windowFeatures:(WKWindowFeatures *)f {
    NSURL *u = a.request.URL;
    if (!u || !u.scheme.length || [u.scheme isEqual:@"about"]) return nil;
    if ([u.scheme isEqual:@"app"] || ([u.scheme hasPrefix:@"http"] && [self allowed:u])) [w loadRequest:a.request];
    else [self external:u];
    return nil;
}

#pragma mark dialogs and permissions

- (UIViewController *)top {
    UIViewController *v = self;
    while (v.presentedViewController && !v.presentedViewController.isBeingDismissed) v = v.presentedViewController;
    return v;
}
- (void)dialog:(NSString *)title text:(NSString *)text input:(NSString *)input buttons:(NSArray *)buttons done:(void (^)(NSInteger, NSString *))done {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:title message:text preferredStyle:UIAlertControllerStyleAlert];
    if (input) [a addTextFieldWithConfigurationHandler:^(UITextField *f) { f.text = input; }];
    __weak UIAlertController *wa = a;
    [buttons enumerateObjectsUsingBlock:^(id b, NSUInteger i, BOOL *stop) {
        [a addAction:[UIAlertAction actionWithTitle:[b description] style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) {
            done((NSInteger)i, wa.textFields.firstObject.text ?: @""); }]];
    }];
    [[self top] presentViewController:a animated:YES completion:nil];
}
- (void)webView:(WKWebView *)w runJavaScriptAlertPanelWithMessage:(NSString *)m initiatedByFrame:(WKFrameInfo *)f completionHandler:(void (^)(void))done {
    [self dialog:nil text:m input:nil buttons:@[@"OK"] done:^(NSInteger i, NSString *t) { done(); }];
}
- (void)webView:(WKWebView *)w runJavaScriptConfirmPanelWithMessage:(NSString *)m initiatedByFrame:(WKFrameInfo *)f completionHandler:(void (^)(BOOL))done {
    [self dialog:nil text:m input:nil buttons:@[@"Cancel", @"OK"] done:^(NSInteger i, NSString *t) { done(i == 1); }];
}
- (void)webView:(WKWebView *)w runJavaScriptTextInputPanelWithPrompt:(NSString *)m defaultText:(NSString *)d initiatedByFrame:(WKFrameInfo *)f completionHandler:(void (^)(NSString *))done {
    [self dialog:nil text:m input:d ?: @"" buttons:@[@"Cancel", @"OK"] done:^(NSInteger i, NSString *t) { done(i == 1 ? t : nil); }];
}
- (void)webView:(WKWebView *)w requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)o initiatedByFrame:(WKFrameInfo *)f
           type:(WKMediaCaptureType)t decisionHandler:(void (^)(WKPermissionDecision))done {
    // iOS itself still asks once for the camera or microphone.
    done([o.protocol isEqual:@"app"] ? WKPermissionDecisionGrant : WKPermissionDecisionPrompt);
}

#pragma mark bridge

- (void)userContentController:(WKUserContentController *)c didReceiveScriptMessage:(WKScriptMessage *)m replyHandler:(Reply)reply {
    // Only bundled pages may use the bridge, even if the web view later shows a remote page.
    if (!m.frameInfo.isMainFrame || ![m.frameInfo.securityOrigin.protocol isEqual:@"app"])
        return reply(nil, @"The bridge isn't available to this page");
    if (![m.body isKindOfClass:NSDictionary.class]) return reply(nil, @"Bad request");
    NSDictionary *a = m.body;
    NSString *op = a[@"op"];
    SEL s = NSSelectorFromString([NSString stringWithFormat:@"op_%@:reply:", op]);
    if (![self respondsToSelector:s]) return reply(nil, [@"Unknown operation " stringByAppendingString:op ?: @"?"]);
    Reply onMain = ^(id v, NSString *e) { dispatch_async(dispatch_get_main_queue(), ^{ reply(e ? nil : (v ?: NSNull.null), e); }); };
    void (*call)(id, SEL, id, id) = (void *)[self methodForSelector:s];
    BOOL slow = [op hasPrefix:@"fs"] || [op hasPrefix:@"sql"];
    if (slow) dispatch_async(self.work, ^{ @try { call(self, s, a, onMain); } @catch (NSException *x) { onMain(nil, x.reason); } });
    else @try { call(self, s, a, onMain); } @catch (NSException *x) { onMain(nil, x.reason); }
}

- (void)op_log:(NSDictionary *)a reply:(Reply)r { Log([NSString stringWithFormat:@"js %@: %@", a[@"level"], a[@"text"]]); r(nil, nil); }
- (void)op_open:(NSDictionary *)a reply:(Reply)r {
    NSURL *u = [NSURL URLWithString:a[@"url"]];
    if (!u) return r(nil, @"Bad address");
    [self external:u];
    r(@YES, nil);
}
- (void)op_exit:(NSDictionary *)a reply:(Reply)r {
    r(nil, nil);
    [UIApplication.sharedApplication performSelector:NSSelectorFromString(@"suspend")];
}
- (void)op_uncover:(NSDictionary *)a reply:(Reply)r { [self uncover]; r(nil, nil); }
- (void)op_vibrate:(NSDictionary *)a reply:(Reply)r { AudioServicesPlaySystemSound(kSystemSoundID_Vibrate); r(nil, nil); }
- (void)op_haptic:(NSDictionary *)a reply:(Reply)r {
    NSString *s = a[@"style"];
    if ([s isEqual:@"selection"]) [[UISelectionFeedbackGenerator new] selectionChanged];
    else if ([@[@"SUCCESS", @"WARNING", @"ERROR"] containsObject:s])
        [[UINotificationFeedbackGenerator new] notificationOccurred:[s isEqual:@"SUCCESS"] ? UINotificationFeedbackTypeSuccess
            : [s isEqual:@"WARNING"] ? UINotificationFeedbackTypeWarning : UINotificationFeedbackTypeError];
    else [[[UIImpactFeedbackGenerator alloc] initWithStyle:[s isEqual:@"LIGHT"] ? UIImpactFeedbackStyleLight
            : [s isEqual:@"MEDIUM"] ? UIImpactFeedbackStyleMedium : UIImpactFeedbackStyleHeavy] impactOccurred];
    r(nil, nil);
}
- (void)op_statusBar:(NSDictionary *)a reply:(Reply)r {
    if (a[@"hidden"]) self.barHidden = [a[@"hidden"] boolValue];
    if (a[@"light"]) self.lightBar = [a[@"light"] boolValue];
    if (a[@"overlay"]) { self.fullscreen = [a[@"overlay"] boolValue]; [self layout]; }
    if ([a[@"color"] isKindOfClass:NSString.class]) {
        unsigned v = 0;
        NSString *hex = [a[@"color"] stringByReplacingOccurrencesOfString:@"#" withString:@""];
        if (hex.length >= 6 && [[NSScanner scannerWithString:[hex substringFromIndex:hex.length - 6]] scanHexInt:&v])
            self.view.backgroundColor = [UIColor colorWithRed:((v >> 16) & 255) / 255.0 green:((v >> 8) & 255) / 255.0 blue:(v & 255) / 255.0 alpha:1];
    }
    [self setNeedsStatusBarAppearanceUpdate];
    r(@{@"hidden":@(self.barHidden), @"overlay":@(self.fullscreen)}, nil);
}
- (void)op_orientation:(NSDictionary *)a reply:(Reply)r {
    self.mask = [self maskFor:[a[@"to"] isKindOfClass:NSString.class] ? a[@"to"] : @"any"];
    if (@available(iOS 16.0, *)) {
        [self setNeedsUpdateOfSupportedInterfaceOrientations];
        [self.view.window.windowScene requestGeometryUpdateWithPreferences:
            [[UIWindowSceneGeometryPreferencesIOS alloc] initWithInterfaceOrientations:self.mask] errorHandler:^(NSError *e) {}];
    } else {
        NSInteger to = self.mask == UIInterfaceOrientationMaskPortrait ? UIInterfaceOrientationPortrait
            : self.mask == UIInterfaceOrientationMaskLandscape ? UIInterfaceOrientationLandscapeRight : UIInterfaceOrientationUnknown;
        [UIDevice.currentDevice setValue:@(to) forKey:@"orientation"];
        [UIViewController attemptRotationToDeviceOrientation];
    }
    r(nil, nil);
}
- (void)op_awake:(NSDictionary *)a reply:(Reply)r { UIApplication.sharedApplication.idleTimerDisabled = [a[@"on"] boolValue]; r(nil, nil); }
- (void)op_network:(NSDictionary *)a reply:(Reply)r { r(@{@"type":self.connection}, nil); }
- (void)op_battery:(NSDictionary *)a reply:(Reply)r { r([self batteryInfo], nil); }
- (void)op_hideKeyboard:(NSDictionary *)a reply:(Reply)r { [self.view endEditing:YES]; r(nil, nil); }
- (void)op_clipSet:(NSDictionary *)a reply:(Reply)r { UIPasteboard.generalPasteboard.string = a[@"text"]; r(nil, nil); }
- (void)op_clipGet:(NSDictionary *)a reply:(Reply)r { r(UIPasteboard.generalPasteboard.string ?: @"", nil); }
- (void)op_dialog:(NSDictionary *)a reply:(Reply)r {
    NSArray *b = [a[@"buttons"] count] ? a[@"buttons"] : @[@"OK"];
    [self dialog:a[@"title"] text:a[@"text"] input:[a[@"input"] isKindOfClass:NSString.class] ? a[@"input"] : nil buttons:b
            done:^(NSInteger i, NSString *t) { r(@{@"index":@(i), @"text":t}, nil); }];
}
- (void)op_share:(NSDictionary *)a reply:(Reply)r {
    NSMutableArray *items = [NSMutableArray new];
    if ([a[@"text"] length]) [items addObject:a[@"text"]];
    for (NSString *u in a[@"urls"]) {
        NSURL *url = [u hasPrefix:@"file:"] ? [NSURL fileURLWithPath:[self path:u]] : [NSURL URLWithString:u];
        if (url) [items addObject:url];
    }
    if ([a[@"data"] isKindOfClass:NSString.class]) {   // a download made by the page
        NSString *name = [[a[@"name"] description] lastPathComponent];
        NSString *p = [NSTemporaryDirectory() stringByAppendingPathComponent:name.length ? name : @"download"];
        [[[NSData alloc] initWithBase64EncodedString:a[@"data"] options:1] writeToFile:p atomically:YES];
        [items addObject:[NSURL fileURLWithPath:p]];
    }
    if (!items.count) return r(nil, @"Nothing to share");
    UIActivityViewController *v = [[UIActivityViewController alloc] initWithActivityItems:items applicationActivities:nil];
    v.popoverPresentationController.sourceView = self.view;
    v.popoverPresentationController.sourceRect = CGRectMake(CGRectGetMidX(self.view.bounds), CGRectGetMidY(self.view.bounds), 1, 1);
    v.completionWithItemsHandler = ^(UIActivityType t, BOOL ok, NSArray *ret, NSError *e) { r(@{@"completed":@(ok), @"app":t ?: @""}, nil); };
    [[self top] presentViewController:v animated:YES completion:nil];
}
- (void)op_http:(NSDictionary *)a reply:(Reply)r {
    NSURL *u = [NSURL URLWithString:a[@"url"]];
    if (![u.scheme hasPrefix:@"http"]) return r(nil, @"Bad address");
    NSMutableURLRequest *q = [NSMutableURLRequest requestWithURL:u];
    q.HTTPMethod = a[@"method"] ?: @"GET";
    if (a[@"timeout"]) q.timeoutInterval = MAX(1, [a[@"timeout"] doubleValue]);
    [(NSDictionary *)a[@"headers"] enumerateKeysAndObjectsUsingBlock:^(id k, id v, BOOL *s) { [q setValue:[v description] forHTTPHeaderField:k]; }];
    if ([a[@"body"] isKindOfClass:NSString.class])
        q.HTTPBody = [a[@"base64"] boolValue] ? [[NSData alloc] initWithBase64EncodedString:a[@"body"] options:1] : [a[@"body"] dataUsingEncoding:NSUTF8StringEncoding];
    [[NSURLSession.sharedSession dataTaskWithRequest:q completionHandler:^(NSData *d, NSURLResponse *resp, NSError *e) {
        if (e) return r(nil, e.localizedDescription);
        NSHTTPURLResponse *h = (id)resp;
        NSString *text = [a[@"binary"] boolValue] ? nil : [[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding];
        r(@{@"status":@(h.statusCode), @"url":h.URL.absoluteString, @"headers":h.allHeaderFields,
            @"data":text ?: [d base64EncodedStringWithOptions:0], @"base64":@(text == nil)}, nil);
    }] resume];
}

#pragma mark files (confined to the app's own container, plus read-only bundled assets)

- (NSString *)path:(NSString *)p {
    if ([p hasPrefix:@"file://"]) p = [p substringFromIndex:7].stringByRemovingPercentEncoding ?: @"";
    if ([p hasPrefix:@"/android_asset/www"]) p = [p substringFromIndex:18];
    else if ([p hasPrefix:@"/android_asset"]) p = [p substringFromIndex:14];
    else {
        p = p.stringByStandardizingPath;
        NSString *home = Home().stringByStandardizingPath;
        if ([p isEqual:home] || [p hasPrefix:[home stringByAppendingString:@"/"]]) return p;
        [NSException raise:@"a2i" format:@"ACCESS_DENIED"];
    }
    NSString *www = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"www"].stringByStandardizingPath;
    p = [www stringByAppendingPathComponent:p].stringByStandardizingPath;
    if (![p hasPrefix:www]) [NSException raise:@"a2i" format:@"ACCESS_DENIED"];
    return p;
}
- (NSDictionary *)stat:(NSString *)p {
    NSDictionary *d = [NSFileManager.defaultManager attributesOfItemAtPath:p error:nil];
    if (!d) return @{@"exists":@NO};
    return @{@"exists":@YES, @"dir":@([d.fileType isEqual:NSFileTypeDirectory]), @"size":@(d.fileSize),
             @"mtime":@(floor(d.fileModificationDate.timeIntervalSince1970 * 1000)),
             @"ctime":@(floor(d.fileCreationDate.timeIntervalSince1970 * 1000))};
}
- (void)op_fsStat:(NSDictionary *)a reply:(Reply)r { r([self stat:[self path:a[@"path"]]], nil); }
- (void)op_fsList:(NSDictionary *)a reply:(Reply)r {
    NSString *p = [self path:a[@"path"]];
    NSArray *names = [NSFileManager.defaultManager contentsOfDirectoryAtPath:p error:nil];
    if (!names) return r(nil, @"NOT_FOUND");
    NSMutableArray *out = [NSMutableArray new];
    for (NSString *n in [names sortedArrayUsingSelector:@selector(compare:)]) {
        NSMutableDictionary *s = [[self stat:[p stringByAppendingPathComponent:n]] mutableCopy];
        s[@"name"] = n;
        [out addObject:s];
    }
    r(out, nil);
}
- (void)op_fsRead:(NSDictionary *)a reply:(Reply)r {
    NSData *d = [NSData dataWithContentsOfFile:[self path:a[@"path"]] options:NSDataReadingMappedIfSafe error:nil];
    if (!d) return r(nil, @"NOT_FOUND");
    unsigned long long s = [a[@"start"] unsignedLongLongValue], e = a[@"end"] ? [a[@"end"] unsignedLongLongValue] : d.length;
    s = MIN(s, d.length); e = MAX(s, MIN(e, d.length));
    r([[d subdataWithRange:NSMakeRange(s, e - s)] base64EncodedStringWithOptions:0], nil);
}
- (void)op_fsWrite:(NSDictionary *)a reply:(Reply)r {
    NSString *p = [self path:a[@"path"]];
    NSFileManager *fm = NSFileManager.defaultManager;
    NSData *d = [[NSData alloc] initWithBase64EncodedString:a[@"data"] ?: @"" options:1];
    if ([a[@"mkdir"] boolValue])
        [fm createDirectoryAtPath:p.stringByDeletingLastPathComponent withIntermediateDirectories:YES attributes:nil error:nil];
    if (![fm fileExistsAtPath:p] && ![fm createFileAtPath:p contents:nil attributes:nil]) return r(nil, @"NOT_FOUND");
    NSFileHandle *h = [NSFileHandle fileHandleForWritingAtPath:p];
    if (!h) return r(nil, @"NO_MODIFICATION_ALLOWED");
    if (a[@"truncate"]) [h truncateFileAtOffset:[a[@"truncate"] unsignedLongLongValue]];
    if ([a[@"append"] boolValue]) [h seekToEndOfFile]; else [h seekToFileOffset:[a[@"offset"] unsignedLongLongValue]];
    [h writeData:d];
    [h closeFile];
    r(@(d.length), nil);
}
- (void)op_fsMkdir:(NSDictionary *)a reply:(Reply)r {
    NSError *e;
    BOOL ok = [NSFileManager.defaultManager createDirectoryAtPath:[self path:a[@"path"]]
        withIntermediateDirectories:[a[@"recursive"] boolValue] attributes:nil error:&e];
    r(@YES, ok ? nil : e.code == NSFileWriteFileExistsError ? @"PATH_EXISTS" : @"NOT_FOUND");
}
- (void)op_fsRemove:(NSDictionary *)a reply:(Reply)r {
    NSString *p = [self path:a[@"path"]];
    if ([p isEqual:Home().stringByStandardizingPath]) return r(nil, @"NO_MODIFICATION_ALLOWED");
    if (![self stat:p][@"dir"]) return r(nil, @"NOT_FOUND");
    if (![a[@"recursive"] boolValue] && [[self stat:p][@"dir"] boolValue]
        && [NSFileManager.defaultManager contentsOfDirectoryAtPath:p error:nil].count) return r(nil, @"INVALID_MODIFICATION");
    r(@YES, [NSFileManager.defaultManager removeItemAtPath:p error:nil] ? nil : @"NO_MODIFICATION_ALLOWED");
}
- (void)op_fsMove:(NSDictionary *)a reply:(Reply)r {
    NSString *from = [self path:a[@"from"]], *to = [self path:a[@"to"]];
    NSFileManager *fm = NSFileManager.defaultManager;
    if (![fm fileExistsAtPath:from]) return r(nil, @"NOT_FOUND");
    if ([from isEqual:to]) return r(nil, @"INVALID_MODIFICATION");
    NSDictionary *s = [self stat:to];
    if ([s[@"dir"] boolValue] && [fm contentsOfDirectoryAtPath:to error:nil].count) return r(nil, @"INVALID_MODIFICATION");
    if ([s[@"exists"] boolValue]) [fm removeItemAtPath:to error:nil];
    BOOL ok = [a[@"copy"] boolValue] ? [fm copyItemAtPath:from toPath:to error:nil] : [fm moveItemAtPath:from toPath:to error:nil];
    r(@YES, ok ? nil : @"INVALID_MODIFICATION");
}

#pragma mark sqlite

- (NSString *)dbPath:(NSString *)name {
    NSString *dir = [Home() stringByAppendingPathComponent:@"Library/LocalDatabase"];
    [NSFileManager.defaultManager createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
    return [dir stringByAppendingPathComponent:name.lastPathComponent];
}
- (void)op_sqlOpen:(NSDictionary *)a reply:(Reply)r {
    NSString *n = a[@"name"], *p = [self dbPath:n];
    if (self.dbs[n]) return r(@YES, nil);
    NSString *pre = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:[@"www" stringByAppendingPathComponent:n.lastPathComponent]];
    if ([a[@"prepopulated"] boolValue] && ![NSFileManager.defaultManager fileExistsAtPath:p])
        [NSFileManager.defaultManager copyItemAtPath:pre toPath:p error:nil];
    sqlite3 *db = NULL;
    if (sqlite3_open(p.fileSystemRepresentation, &db) != SQLITE_OK) { sqlite3_close(db); return r(nil, @"Could not open database"); }
    self.dbs[n] = [NSValue valueWithPointer:db];
    r(@YES, nil);
}
- (void)op_sqlClose:(NSDictionary *)a reply:(Reply)r {
    NSString *n = a[@"name"];
    if (self.dbs[n]) sqlite3_close_v2(self.dbs[n].pointerValue);
    [self.dbs removeObjectForKey:n];
    if ([a[@"delete"] boolValue]) [NSFileManager.defaultManager removeItemAtPath:[self dbPath:n] error:nil];
    r(@YES, nil);
}
- (void)op_sqlRun:(NSDictionary *)a reply:(Reply)r {
    NSValue *v = self.dbs[a[@"name"]];
    if (!v) return r(nil, @"Database is not open");
    sqlite3 *db = v.pointerValue;
    NSMutableArray *out = [NSMutableArray new];
    for (NSDictionary *q in a[@"batch"]) {
        sqlite3_stmt *st = NULL;
        int before = sqlite3_total_changes(db);
        int rc = sqlite3_prepare_v2(db, [q[@"sql"] UTF8String], -1, &st, NULL);
        NSMutableArray *rows = [NSMutableArray new];
        if (rc == SQLITE_OK) {
            NSArray *params = [q[@"params"] isKindOfClass:NSArray.class] ? q[@"params"] : @[];
            for (int i = 0; i < (int)params.count; i++) {
                id p = params[i];
                if (p == NSNull.null) sqlite3_bind_null(st, i + 1);
                else if ([p isKindOfClass:NSNumber.class]) {
                    double d = [p doubleValue];
                    if (d == floor(d) && fabs(d) < 9.0e15) sqlite3_bind_int64(st, i + 1, [p longLongValue]);
                    else sqlite3_bind_double(st, i + 1, d);
                } else sqlite3_bind_text(st, i + 1, [[p description] UTF8String], -1, SQLITE_TRANSIENT);
            }
            while ((rc = sqlite3_step(st)) == SQLITE_ROW) {
                NSMutableDictionary *row = [NSMutableDictionary new];
                for (int c = 0; c < sqlite3_column_count(st); c++) {
                    id x = NSNull.null;
                    switch (sqlite3_column_type(st, c)) {
                        case SQLITE_INTEGER: x = @(sqlite3_column_int64(st, c)); break;
                        case SQLITE_FLOAT: x = @(sqlite3_column_double(st, c)); break;
                        case SQLITE_TEXT: x = [NSString stringWithUTF8String:(const char *)sqlite3_column_text(st, c)] ?: @""; break;
                        case SQLITE_BLOB: x = [[NSData dataWithBytes:sqlite3_column_blob(st, c) length:sqlite3_column_bytes(st, c)] base64EncodedStringWithOptions:0]; break;
                    }
                    row[@(sqlite3_column_name(st, c))] = x;
                }
                [rows addObject:row];
            }
        }
        if (rc == SQLITE_DONE || rc == SQLITE_OK) {
            int changed = sqlite3_total_changes(db) - before;
            NSMutableDictionary *res = [@{@"rows":rows, @"rowsAffected":@(changed)} mutableCopy];
            if (changed) res[@"insertId"] = @(sqlite3_last_insert_rowid(db));
            [out addObject:@{@"type":@"success", @"result":res}];
        } else [out addObject:@{@"type":@"error", @"result":@{@"code":@(rc == SQLITE_CONSTRAINT ? 6 : rc == SQLITE_ERROR ? 5 : 0), @"message":@(sqlite3_errmsg(db))}}];
        sqlite3_finalize(st);
    }
    r(out, nil);
}
@end

@interface App : UIResponder <UIApplicationDelegate>
@property (nonatomic) UIWindow *window;
@end
@implementation App
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    NSData *d = [NSData dataWithContentsOfFile:[NSBundle.mainBundle pathForResource:@"a2i" ofType:@"json"]];
    gConfig = d ? [NSJSONSerialization JSONObjectWithData:d options:0 error:nil] : nil;
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    self.window.rootViewController = [Host new];
    [self.window makeKeyAndVisible];
    return YES;
}
@end

int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, @"App"); }
}
