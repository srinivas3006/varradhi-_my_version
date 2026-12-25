// Controlled native evidence entry point. Not the normal APK entry point.
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:vaaradhi/controllers/ugc_controller.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/category.dart';
import 'package:vaaradhi/models/ugc_draft.dart';
import 'package:vaaradhi/models/reporter_post.dart';
import 'package:vaaradhi/screens/create_post_screen.dart';
import 'package:vaaradhi/screens/home_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/theme/app_theme.dart';
import 'package:vaaradhi/widgets/bottom_nav_bar.dart';

class _Api implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? b, Future<void>? c) async {
    dynamic data = [];
    if (o.path.contains('categories')) {
      data = [for (final (slug,name) in [('local','స్థానిక వార్తలు'),('education','విద్య'),('sports','Sports')])
        {'id':slug,'slug':slug,'name':name,'is_active':true,'order':0}];
    }
    debugPrint('CREATOR_CONTROLLED_API ${o.method} ${o.path}');
    return ResponseBody.fromString(jsonEncode({'data':data,'meta':{},'errors':null}),200,
      headers:{Headers.contentTypeHeader:[Headers.jsonContentType]});
  }
  @override
  void close({bool force=false}) {}
}
class _Controller extends UgcController {
  _Controller(this.stage);
  final int stage;
  @override Future<bool> resumeUnfinishedUpload() async => false;
  @override Future<void> loadCategories() async {}
  @override List<Category> get categories => [for (final (s,n) in [('local','స్థానిక వార్తలు'),('education','విద్య'),('long','గ్రామీణ ప్రాంతాల అభివృద్ధి విశేషాలు')])
    Category(id:s,name:n,slug:s,icon:'',order:0,isActive:true)];
  @override PostType get type => stage==2||stage==4 ? PostType.video : PostType.image;
  @override List<String> get selectedImagePaths => stage==3 ? ['${Directory.systemTemp.path}/creator-photo.png'] : [];
  @override List<String> get selectedVideoPaths => stage==4 ? ['${Directory.systemTemp.path}/creator-video.mp4'] : [];
  @override String? get selectedVideoPath => selectedVideoPaths.firstOrNull;
  @override bool get hasGpsFix => true;
  @override String get locationLabel => 'సూర్యాపేట, చివ్వెంల మండలం, తెలంగాణ';
  @override bool get isSubmittingOrUploading => stage==5;
  @override UgcUploadStatus get status => stage==5 ? UgcUploadStatus.uploading : UgcUploadStatus.idle;
  @override double get uploadProgress => .45;
  @override String? get errorMessage => stage==6 ? 'Controlled fixture: upload failed. Retry your existing submission.' : null;
}
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const MaterialApp(home:Scaffold(body:Center(child:CircularProgressIndicator()))));
  await WidgetsBinding.instance.endOfFrame;
  await (FontLoader('Mandali')..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'))).load();
  ApiClient.instance.dio.httpClientAdapter=_Api();
  AppState.instance.isLoggedIn=true; AppState.instance.isReporter=true;
  AppState.instance.deviceId='creator-controlled-fixture'; AppState.instance.authToken=null;
  AppState.instance.ugcMobileVerified=false; AppState.instance.contentLanguagePrompted=true;
  runApp(const _Probe());
}
class _Probe extends StatefulWidget {
  const _Probe();
  @override State<_Probe> createState()=>_ProbeState();
}
class _ProbeState extends State<_Probe> {
  int stage=0;
  _Controller controller=_Controller(0);
  void next() {
    final old=controller;
    setState(() {stage=(stage+1)%8;controller=_Controller(stage);
      AppState.instance.ugcMobileVerified=stage==7;
      AppState.instance.ugcVerifiedMobile=stage==7?'9876543210':'';});
    WidgetsBinding.instance.addPostFrameCallback((_)=>old.dispose());
    debugPrint('CREATOR_AUDIT_STAGE $stage');
  }
  @override void dispose(){controller.dispose();super.dispose();}
  @override Widget build(BuildContext context)=>MaterialApp(
    theme:AppTheme.light('Test').copyWith(textTheme:ThemeData(fontFamily:'Mandali').textTheme),
    home:Stack(children:[
      if(stage==0) const HomeScreen(initialTabIndex:2)
      else Scaffold(body:CreatePostScreen(key:ValueKey(stage),controller:controller),
        bottomNavigationBar:BottomNavBar(currentIndex:2,onTap:(_){})),
      Positioned(top:MediaQueryData.fromView(View.of(context)).padding.top+6,right:6,
        child:Material(color:Colors.black87,borderRadius:BorderRadius.circular(8),
          child:TextButton(onPressed:next,child:Text('Fixture $stage →',style:const TextStyle(color:Colors.white,fontSize:10))))),
    ]));
}
